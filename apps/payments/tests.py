from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from apps.accounts.models import User
from .models import PaymentRecord, normalize_fintech_company


class PaymentTests(TestCase):
    def test_fintech_normalization(self):
        self.assertEqual(normalize_fintech_company('Airtel Payments Bank'), PaymentRecord.FintechCompany.AIRTEL)
        self.assertEqual(normalize_fintech_company('FinoPay'), PaymentRecord.FintechCompany.FINOPAY)
        self.assertEqual(normalize_fintech_company('NSDL PB'), PaymentRecord.FintechCompany.NSDL)
        self.assertEqual(normalize_fintech_company('Spice Money Ltd'), PaymentRecord.FintechCompany.SPICE_MONEY)
        self.assertEqual(normalize_fintech_company(''), PaymentRecord.FintechCompany.UNSPECIFIED)

    def test_payment_api_filtering(self):
        user = User.objects.create_user(username='pay_op', password='StrongPass!123', role=User.Role.OPERATOR)
        PaymentRecord.objects.create(
            payment_datetime=timezone.now(),
            fintech_company=PaymentRecord.FintechCompany.NSDL,
            reference_number='NSDL-1',
            payment_amount=Decimal('25000.00'),
        )
        PaymentRecord.objects.create(
            payment_datetime=timezone.now(),
            fintech_company=PaymentRecord.FintechCompany.AIRTEL,
            reference_number='AIR-1',
            payment_amount=Decimal('10000.00'),
        )
        self.client.force_login(user)
        resp = self.client.get('/payments/api/?fintech_company=NSDL')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['count'], 1)
