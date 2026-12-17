from decimal import Decimal
from django.test import TestCase
from django.urls import reverse
from apps.accounts.models import User
from apps.clients.models import Client
from .models import UsdtSale


class SalesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='sales_op', password='StrongPass!123', role=User.Role.OPERATOR)
        self.client_obj = Client.objects.create(name='Beta Traders')

    def test_api_requires_auth_and_lists_sales(self):
        resp_anon = self.client.get('/sales/api/')
        self.assertIn(resp_anon.status_code, (401, 403))

        UsdtSale.objects.create(
            client=self.client_obj,
            client_name_raw='Beta Traders',
            transaction_date='2026-12-01',
            usdt_quantity=Decimal('500'),
            selling_rate=Decimal('87.00'),
            total_amount=Decimal('43500.00'),
            reference_number='TXN-500',
        )
        self.client.force_login(self.user)
        resp_auth = self.client.get('/sales/api/')
        self.assertEqual(resp_auth.status_code, 200)
        self.assertEqual(resp_auth.json()['count'], 1)

    def test_create_sale_computes_total_when_qty_and_rate_given(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            reverse('sales:create'),
            {
                'client': self.client_obj.pk,
                'transaction_date': '2026-12-02',
                'usdt_quantity': '200',
                'selling_rate': '86.00',
                'reference_number': 'TXN-200',
                'payment_status': UsdtSale.PaymentStatus.UNPAID,
            },
        )
        self.assertEqual(resp.status_code, 302)
        sale = UsdtSale.objects.get(reference_number='TXN-200')
        self.assertEqual(sale.total_amount, Decimal('17200.00'))
