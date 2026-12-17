from decimal import Decimal
from django.test import TestCase
from django.urls import reverse
from apps.accounts.models import User
from apps.clients.models import Client
from apps.sales.models import UsdtSale
from .services import build_report_dataset, render_excel_bytes, render_pdf_bytes


class ReportsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='rep_user', password='StrongPass!123', role=User.Role.OPERATOR)
        self.c1 = Client.objects.create(name='Client One', internal_notes='SECRET INTERNAL NOTE')
        self.c2 = Client.objects.create(name='Client Two')
        UsdtSale.objects.create(
            client=self.c1,
            client_name_raw='Client One',
            transaction_date='2026-12-01',
            usdt_quantity=Decimal('100'),
            total_amount=Decimal('8600.00'),
            reference_number='R-1',
            remarks='INTERNAL REMARK DO NOT EXPOSE',
        )
        UsdtSale.objects.create(
            client=self.c2,
            client_name_raw='Client Two',
            transaction_date='2026-12-01',
            usdt_quantity=Decimal('999'),
            total_amount=Decimal('85000.00'),
            reference_number='R-2',
        )

    def test_client_facing_statement_excludes_internal_notes_and_other_clients(self):
        dataset = build_report_dataset('client_statement', client_id=self.c1.pk)
        flat = str(dataset)
        self.assertIn('Client One', flat)
        self.assertNotIn('Client Two', flat)
        self.assertNotIn('SECRET INTERNAL NOTE', flat)
        self.assertNotIn('INTERNAL REMARK DO NOT EXPOSE', flat)

        pdf_bytes = render_pdf_bytes(dataset)
        xlsx_bytes = render_excel_bytes(dataset)
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))
        self.assertTrue(xlsx_bytes.startswith(b'PK'))

    def test_report_download_endpoints(self):
        self.client.force_login(self.user)
        resp_pdf = self.client.get(reverse('reports:download') + '?report_type=daily_sales&format=pdf')
        self.assertEqual(resp_pdf.status_code, 200)
        self.assertEqual(resp_pdf['Content-Type'], 'application/pdf')

        resp_xlsx = self.client.get(reverse('reports:download') + '?report_type=daily_sales&format=excel')
        self.assertEqual(resp_xlsx.status_code, 200)
        self.assertIn('spreadsheetml', resp_xlsx['Content-Type'])
