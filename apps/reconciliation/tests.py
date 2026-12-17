from datetime import date, datetime
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from apps.accounts.models import User
from apps.clients.models import Client
from apps.payments.models import PaymentRecord
from apps.sales.models import UsdtSale
from .engine import confirm_match, create_manual_match, run_matching_engine, unmatch_transaction
from .models import MatchDecisionHistory, TransactionMatch


class ReconciliationEngineTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='recon_op', password='StrongPass!123', role=User.Role.OPERATOR)
        self.client_a = Client.objects.create(name='Client A')

    def test_exact_reference_auto_matches(self):
        sale = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 1),
            usdt_quantity=Decimal('1000'),
            total_amount=Decimal('86000.00'),
            reference_number='AIR-1001',
        )
        pay = PaymentRecord.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            payment_datetime=timezone.make_aware(datetime(2026, 12, 1, 12, 0)),
            fintech_company=PaymentRecord.FintechCompany.AIRTEL,
            reference_number='air 1001',
            payment_amount=Decimal('86000.00'),
        )
        res = run_matching_engine(actor=self.user)
        self.assertEqual(res['auto_confirmed'], 1)
        sale.refresh_from_db()
        pay.refresh_from_db()
        self.assertEqual(sale.matching_status, UsdtSale.MatchingStatus.MATCHED)
        self.assertEqual(sale.payment_status, UsdtSale.PaymentStatus.PAID)
        self.assertEqual(pay.matching_status, PaymentRecord.MatchingStatus.MATCHED)

    def test_uncertain_match_sent_to_manual_review_not_auto_confirmed(self):
        sale = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 2),
            usdt_quantity=Decimal('500'),
            total_amount=Decimal('43000.00'),
            reference_number='SALE-REF-X',
        )
        pay = PaymentRecord.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            payment_datetime=timezone.make_aware(datetime(2026, 12, 2, 15, 0)),
            fintech_company=PaymentRecord.FintechCompany.FINOPAY,
            reference_number='UTR-DIFFERENT',
            payment_amount=Decimal('43000.00'),
        )
        res = run_matching_engine(actor=self.user)
        self.assertEqual(res['auto_confirmed'], 0)
        self.assertEqual(res['sent_to_review'], 1)

        match = TransactionMatch.objects.get(sale=sale, payment=pay)
        self.assertFalse(match.is_confirmed)
        self.assertEqual(match.match_status, TransactionMatch.MatchStatus.PENDING_VERIFICATION)

        confirm_match(match.pk, actor=self.user)
        sale.refresh_from_db()
        self.assertEqual(sale.matching_status, UsdtSale.MatchingStatus.MATCHED)

    def test_partial_manual_match_and_unmatch(self):
        sale = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 3),
            usdt_quantity=Decimal('1000'),
            total_amount=Decimal('86000.00'),
            reference_number='SPICE-1',
        )
        pay = PaymentRecord.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            payment_datetime=timezone.now(),
            fintech_company=PaymentRecord.FintechCompany.SPICE_MONEY,
            reference_number='UTR-PART-1',
            payment_amount=Decimal('40000.00'),
        )
        m = create_manual_match(sale.pk, pay.pk, Decimal('40000.00'), actor=self.user)
        sale.refresh_from_db()
        self.assertEqual(m.match_status, TransactionMatch.MatchStatus.PARTIALLY_MATCHED)
        self.assertEqual(sale.payment_status, UsdtSale.PaymentStatus.PARTIAL)
        self.assertEqual(sale.pending_amount, Decimal('46000.00'))

        unmatch_transaction(m.pk, actor=self.user)
        sale.refresh_from_db()
        self.assertEqual(sale.matching_status, UsdtSale.MatchingStatus.UNMATCHED)
        self.assertEqual(MatchDecisionHistory.objects.count(), 2)

    def test_fifo_single_lump_sum_payment_splits_across_multiple_sales(self):
        s1 = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 1),
            usdt_quantity=Decimal('500'),
            total_amount=Decimal('50000.00'),
        )
        s2 = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 2),
            usdt_quantity=Decimal('600'),
            total_amount=Decimal('60000.00'),
        )
        s3 = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 3),
            usdt_quantity=Decimal('700'),
            total_amount=Decimal('70000.00'),
        )
        pay = PaymentRecord.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            payment_datetime=timezone.now(),
            fintech_company=PaymentRecord.FintechCompany.AIRTEL,
            payment_amount=Decimal('150000.00'),
        )
        res = run_matching_engine(actor=self.user)
        self.assertEqual(res['auto_confirmed'], 3)

        s1.refresh_from_db()
        s2.refresh_from_db()
        s3.refresh_from_db()
        pay.refresh_from_db()

        self.assertEqual(s1.matching_status, UsdtSale.MatchingStatus.MATCHED)
        self.assertEqual(s2.matching_status, UsdtSale.MatchingStatus.MATCHED)
        self.assertEqual(s3.matching_status, UsdtSale.MatchingStatus.PARTIALLY_MATCHED)
        self.assertEqual(s3.pending_amount, Decimal('30000.00'))
        self.assertEqual(pay.matching_status, PaymentRecord.MatchingStatus.MATCHED)
        self.assertEqual(pay.unallocated_amount, Decimal('0.00'))

    def test_advance_payment_credit_auto_matches_future_sale(self):
        s1 = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 1),
            usdt_quantity=Decimal('500'),
            total_amount=Decimal('50000.00'),
        )
        pay = PaymentRecord.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            payment_datetime=timezone.now(),
            fintech_company=PaymentRecord.FintechCompany.FINOPAY,
            payment_amount=Decimal('70000.00'),
        )
        run_matching_engine(actor=self.user)
        s1.refresh_from_db()
        pay.refresh_from_db()
        self.assertEqual(s1.matching_status, UsdtSale.MatchingStatus.MATCHED)
        self.assertEqual(pay.matching_status, PaymentRecord.MatchingStatus.PARTIALLY_MATCHED)
        self.assertEqual(pay.unallocated_amount, Decimal('20000.00'))

        # Later, a new sale arrives -> remaining 20,000 advance credit applies automatically
        s2 = UsdtSale.objects.create(
            client=self.client_a,
            client_name_raw='Client A',
            transaction_date=date(2026, 12, 5),
            usdt_quantity=Decimal('250'),
            total_amount=Decimal('25000.00'),
        )
        run_matching_engine(actor=self.user)
        s2.refresh_from_db()
        pay.refresh_from_db()
        self.assertEqual(s2.matching_status, UsdtSale.MatchingStatus.PARTIALLY_MATCHED)
        self.assertEqual(s2.confirmed_paid_amount, Decimal('20000.00'))
        self.assertEqual(s2.pending_amount, Decimal('5000.00'))
        self.assertEqual(pay.matching_status, PaymentRecord.MatchingStatus.MATCHED)
        self.assertEqual(pay.unallocated_amount, Decimal('0.00'))
