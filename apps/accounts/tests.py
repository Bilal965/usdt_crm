from django.test import TestCase
from django.urls import reverse
from .models import User


class AccountsAndPermissionsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='admin1', password='StrongPass!123', role=User.Role.ADMIN)
        self.operator = User.objects.create_user(username='op1', password='StrongPass!123', role=User.Role.OPERATOR)
        self.viewer = User.objects.create_user(username='viewer1', password='StrongPass!123', role=User.Role.VIEWER)

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse('reconciliation:dashboard'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/accounts/login/', resp.url)

    def test_login_and_dashboard_responsive_ui(self):
        self.client.force_login(self.operator)
        resp = self.client.get(reverse('reconciliation:dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'bootstrap')
        self.assertContains(resp, 'mobileNav')

    def test_viewer_cannot_create_sale_or_upload_excel(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse('sales:create')).status_code, 403)
        self.assertEqual(self.client.get(reverse('imports:upload')).status_code, 403)

    def test_operator_cannot_manage_users_or_view_audit(self):
        self.client.force_login(self.operator)
        self.assertEqual(self.client.get(reverse('accounts:user_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('audit:list')).status_code, 403)

    def test_admin_can_access_user_list_and_audit(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('accounts:user_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('audit:list')).status_code, 200)
