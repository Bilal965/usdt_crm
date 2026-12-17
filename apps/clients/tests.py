from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from apps.payments.models import PaymentRecord
from apps.reconciliation.engine import create_manual_match
from apps.sales.models import UsdtSale
from .models import Client
from .services import get_client_metrics


class ClientMetricsTests(TestCase):
    def test_outstanding_balance_and_totals(self):
        c = Client.objects.create(name='Alpha Exports', client_code='C-001', internal_notes='VIP internal note')
        s1 = UsdtSale.objects.create(
            client=c,
            client_name_raw='Alpha Exports',
            transaction_date='2026-12-01',
            usdt_quantity=Decimal('1000'),
            selling_rate=Decimal('86.50'),
            total_amount=Decimal('86500.00'),
            reference_number='REF-1',
        )
        p1 = PaymentRecord.objects.create(
            client=c,
            client_name_raw='Alpha Exports',
            payment_datetime=timezone.now(),
            fintech_company=PaymentRecord.FintechCompany.AIRTEL,
            reference_number='REF-1',
            payment_amount=Decimal('50000.00'),
        )
        create_manual_match(s1.pk, p1.pk, Decimal('50000.00'), actor=None)

        m = get_client_metrics(c)
        self.assertEqual(m['total_usdt_purchased'], Decimal('1000'))
        self.assertEqual(m['total_sale_value'], Decimal('86500.00'))
        self.assertEqual(m['total_payments_received'], Decimal('50000.00'))
        self.assertEqual(m['matched_transactions_count'], 1)
        self.assertEqual(m['outstanding_balance'], Decimal('36500.00'))
