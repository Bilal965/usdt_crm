from io import BytesIO
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook
from apps.accounts.models import User
from apps.sales.models import UsdtSale
from .models import ImportBatch
from .services import compute_file_sha256, execute_import_batch, inspect_excel_file, suggest_column_mapping


def _make_excel_bytes(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


class ExcelImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='imp_op', password='StrongPass!123', role=User.Role.OPERATOR)

    def test_upload_rejects_non_excel_extension(self):
        self.client.force_login(self.user)
        bad_file = SimpleUploadedFile('malware.exe', b'MZ...', content_type='application/octet-stream')
        resp = self.client.post(reverse('imports:upload'), {'file_type': ImportBatch.FileType.USDT_SALES, 'original_file': bad_file})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(ImportBatch.objects.count(), 0)

    def test_excel_import_preserves_original_data_flags_missing_and_prevents_duplicates(self):
        content = _make_excel_bytes(
            ['Date', 'Client', 'USDT', 'Rate', 'Ref', 'Custom Note'],
            [
                ['2026-12-01', 'Alpha Corp', 500, 86, 'REF-A1', 'IntactVal1'],
                ['2026-12-02', '', 300, 86, '', 'MissingClientAndRef'],
                ['2026-12-03', 'BadQtyCorp', 'NOT_A_NUM', 86, 'REF-BAD', 'RejectedRow'],
            ],
        )
        f = SimpleUploadedFile('sales.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        batch = ImportBatch.objects.create(
            file_type=ImportBatch.FileType.USDT_SALES,
            original_file=f,
            original_filename='sales.xlsx',
            file_sha256=compute_file_sha256(f),
            uploaded_by=self.user,
        )
        inspected = inspect_excel_file(batch.original_file.path)
        self.assertEqual(inspected['headers'], ['Date', 'Client', 'USDT', 'Rate', 'Ref', 'Custom Note'])
        mapping = suggest_column_mapping(inspected['headers'], ImportBatch.FileType.USDT_SALES)

        execute_import_batch(batch, mapping=mapping, actor=self.user, run_matcher=False)
        self.assertEqual(batch.imported_count, 2)
        self.assertEqual(batch.flagged_count, 1)
        self.assertEqual(batch.rejected_count, 1)

        s1 = UsdtSale.objects.get(reference_number='REF-A1')
        self.assertEqual(s1.original_row_data['Custom Note'], 'IntactVal1')
        self.assertEqual(s1.source_filename, 'sales.xlsx')
        self.assertEqual(s1.source_row_number, 2)

        # Safe re-import skips already-imported rows without duplicating
        f2 = SimpleUploadedFile('sales_reimport.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        batch2 = ImportBatch.objects.create(
            file_type=ImportBatch.FileType.USDT_SALES,
            original_file=f2,
            original_filename='sales_reimport.xlsx',
            file_sha256=compute_file_sha256(f2),
            uploaded_by=self.user,
        )
        execute_import_batch(batch2, mapping=mapping, actor=self.user, run_matcher=False)
        self.assertEqual(batch2.imported_count, 0)
        self.assertEqual(batch2.duplicate_count, 2)

    def test_reset_all_data_requires_admin_post_and_deletes_records_and_files(self):
        import tempfile
        from pathlib import Path
        from django.test import override_settings
        from apps.clients.models import Client

        admin = User.objects.create_user(username='reset_admin', password='StrongPass!123', role=User.Role.ADMIN)

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                content = _make_excel_bytes(['Date', 'Client', 'USDT', 'Rate', 'Ref'], [['2026-12-01', 'Zeta', 100, 86, 'Z-1']])
                f = SimpleUploadedFile('zeta.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                batch = ImportBatch.objects.create(
                    file_type=ImportBatch.FileType.USDT_SALES,
                    original_file=f,
                    original_filename='zeta.xlsx',
                    file_sha256=compute_file_sha256(f),
                    uploaded_by=admin,
                )
                mapping = suggest_column_mapping(['Date', 'Client', 'USDT', 'Rate', 'Ref'], ImportBatch.FileType.USDT_SALES)
                execute_import_batch(batch, mapping=mapping, actor=admin, run_matcher=False)
                saved_path = Path(batch.original_file.path)
                self.assertTrue(saved_path.exists())

                # Operator cannot reset all data
                self.client.force_login(self.user)
                resp_forbidden = self.client.post(reverse('imports:reset_all'))
                self.assertEqual(resp_forbidden.status_code, 403)

                # Admin GET is rejected (POST only)
                self.client.force_login(admin)
                resp_get = self.client.get(reverse('imports:reset_all'))
                self.assertEqual(resp_get.status_code, 405)

                # Admin POST deletes batches, sales, clients, and uploaded file, while keeping User accounts
                resp_ok = self.client.post(reverse('imports:reset_all'))
                self.assertEqual(resp_ok.status_code, 302)
                self.assertEqual(ImportBatch.objects.count(), 0)
                self.assertEqual(UsdtSale.objects.count(), 0)
                self.assertEqual(Client.objects.count(), 0)
                self.assertFalse(saved_path.exists())
                self.assertTrue(User.objects.filter(username='reset_admin').exists())

    def test_fallback_payment_amount_column_used_when_primary_is_zero(self):
        from decimal import Decimal
        from apps.payments.models import PaymentRecord

        content = _make_excel_bytes(
            ['c', 'Particular', 'TOTAL AMT USDT', 'Amount Paid', 'Client Name'],
            [
                ['01.04.2026', 'Paid Sonu RT', 0, 707400, 'AIRTEL'],
                ['02.04.2026', 'Paid AED', -20698576.97, 0, 'AIRTEL'],
                ['03.04.2026', 'Paid to Monty', 3251200, 0, 'AIRTEL'],
            ],
        )
        f = SimpleUploadedFile('task2_sample.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        batch = ImportBatch.objects.create(
            file_type=ImportBatch.FileType.PAYMENTS_RECEIVED,
            original_file=f,
            original_filename='task2_sample.xlsx',
            file_sha256=compute_file_sha256(f),
            uploaded_by=self.user,
        )
        inspected = inspect_excel_file(batch.original_file.path)
        mapping = suggest_column_mapping(
            inspected['headers'], ImportBatch.FileType.PAYMENTS_RECEIVED, preview_rows=inspected['preview']
        )
        self.assertEqual(mapping['payment_amount'], 'Amount Paid')
        self.assertEqual(mapping['fallback_payment_amount'], 'TOTAL AMT USDT')

        execute_import_batch(batch, mapping=mapping, actor=self.user, run_matcher=False)
        self.assertEqual(batch.imported_count, 3)
        self.assertEqual(batch.rejected_count, 0)
        amounts = sorted(PaymentRecord.objects.filter(import_batch=batch).values_list('payment_amount', flat=True))
        self.assertEqual(amounts, [Decimal('707400.00'), Decimal('3251200.00'), Decimal('20698576.97')])
        self.assertEqual(UsdtSale.objects.count(), 2)

    def test_identical_rows_in_same_file_both_imported_and_cryptic_date_detected(self):
        from apps.payments.models import PaymentRecord

        content = _make_excel_bytes(
            ['c', 'Particular', 'Amount Paid', 'Client Name'],
            [
                ['24.07.2026', 'Paid By Tanz', 1018000, 'AIRTEL'],
                ['24.07.2026', 'Paid By Tanz', 1018000, 'AIRTEL'],
            ],
        )
        f = SimpleUploadedFile('airtel_same_day.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        batch = ImportBatch.objects.create(
            file_type=ImportBatch.FileType.PAYMENTS_RECEIVED,
            original_file=f,
            original_filename='airtel_same_day.xlsx',
            file_sha256=compute_file_sha256(f),
            uploaded_by=self.user,
        )
        inspected = inspect_excel_file(batch.original_file.path)
        mapping = suggest_column_mapping(
            inspected['headers'], ImportBatch.FileType.PAYMENTS_RECEIVED, preview_rows=inspected['preview']
        )
        self.assertEqual(mapping['payment_datetime'], 'c')
        self.assertEqual(mapping['bank_details'], 'Particular')

        execute_import_batch(batch, mapping=mapping, actor=self.user, run_matcher=False)
        self.assertEqual(batch.imported_count, 2)
        self.assertEqual(PaymentRecord.objects.filter(import_batch=batch).count(), 2)
        self.assertEqual(
            PaymentRecord.objects.filter(import_batch=batch, fintech_company=PaymentRecord.FintechCompany.AIRTEL).count(),
            2,
        )

        # Re-importing the exact same file skips both safely
        f2 = SimpleUploadedFile('airtel_same_day_reimport.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        batch2 = ImportBatch.objects.create(
            file_type=ImportBatch.FileType.PAYMENTS_RECEIVED,
            original_file=f2,
            original_filename='airtel_same_day_reimport.xlsx',
            file_sha256=compute_file_sha256(f2),
            uploaded_by=self.user,
        )
        execute_import_batch(batch2, mapping=mapping, actor=self.user, run_matcher=False)
        self.assertEqual(batch2.imported_count, 0)
        self.assertEqual(batch2.duplicate_count, 2)

    def test_reset_all_data_requires_admin_post_and_deletes_records_and_files(self):
        import tempfile
        from pathlib import Path
        from django.test import override_settings
        from apps.clients.models import Client

        admin = User.objects.create_user(username='reset_admin', password='StrongPass!123', role=User.Role.ADMIN)

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                content = _make_excel_bytes(['Date', 'Client', 'USDT', 'Rate', 'Ref'], [['2026-12-01', 'Zeta', 100, 86, 'Z-1']])
                f = SimpleUploadedFile('zeta.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                batch = ImportBatch.objects.create(
                    file_type=ImportBatch.FileType.USDT_SALES,
                    original_file=f,
                    original_filename='zeta.xlsx',
                    file_sha256=compute_file_sha256(f),
                    uploaded_by=admin,
                )
                mapping = suggest_column_mapping(['Date', 'Client', 'USDT', 'Rate', 'Ref'], ImportBatch.FileType.USDT_SALES)
                execute_import_batch(batch, mapping=mapping, actor=admin, run_matcher=False)
                saved_path = Path(batch.original_file.path)
                self.assertTrue(saved_path.exists())

                # Operator cannot reset all data
                self.client.force_login(self.user)
                resp_forbidden = self.client.post(reverse('imports:reset_all'))
                self.assertEqual(resp_forbidden.status_code, 403)

                # Admin GET is rejected (POST only)
                self.client.force_login(admin)
                resp_get = self.client.get(reverse('imports:reset_all'))
                self.assertEqual(resp_get.status_code, 405)

                # Admin POST deletes batches, sales, clients, and uploaded file, while keeping User accounts
                resp_ok = self.client.post(reverse('imports:reset_all'))
                self.assertEqual(resp_ok.status_code, 302)
                self.assertEqual(ImportBatch.objects.count(), 0)
                self.assertEqual(UsdtSale.objects.count(), 0)
                self.assertEqual(Client.objects.count(), 0)
                self.assertFalse(saved_path.exists())
                self.assertTrue(User.objects.filter(username='reset_admin').exists())

    def test_fallback_payment_amount_column_used_when_primary_is_zero(self):
        from decimal import Decimal
        from apps.payments.models import PaymentRecord

        content = _make_excel_bytes(
            ['c', 'Particular', 'TOTAL AMT USDT', 'Amount Paid', 'Client Name'],
            [
                ['01.04.2026', 'Paid Sonu RT', 0, 707400, 'AIRTEL'],
                ['02.04.2026', 'Paid AED', -20698576.97, 0, 'AIRTEL'],
                ['03.04.2026', 'Paid to Monty', 3251200, 0, 'AIRTEL'],
            ],
        )
        f = SimpleUploadedFile('task2_sample.xlsx', content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        batch = ImportBatch.objects.create(
            file_type=ImportBatch.FileType.PAYMENTS_RECEIVED,
            original_file=f,
            original_filename='task2_sample.xlsx',
            file_sha256=compute_file_sha256(f),
            uploaded_by=self.user,
        )
        inspected = inspect_excel_file(batch.original_file.path)
        mapping = suggest_column_mapping(
            inspected['headers'], ImportBatch.FileType.PAYMENTS_RECEIVED, preview_rows=inspected['preview']
        )
        self.assertEqual(mapping['payment_amount'], 'Amount Paid')
        self.assertEqual(mapping['fallback_payment_amount'], 'TOTAL AMT USDT')

        execute_import_batch(batch, mapping=mapping, actor=self.user, run_matcher=False)
        self.assertEqual(batch.imported_count, 3)
        self.assertEqual(batch.rejected_count, 0)
        amounts = sorted(PaymentRecord.objects.filter(import_batch=batch).values_list('payment_amount', flat=True))
        self.assertEqual(amounts, [Decimal('707400.00'), Decimal('3251200.00'), Decimal('20698576.97')])
