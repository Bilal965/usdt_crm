from django.test import TestCase
from apps.accounts.models import User
from .models import AuditLog
from .services import log_audit_event


class AuditTests(TestCase):
    def test_log_audit_event_creates_record(self):
        user = User.objects.create_user(username='aud_user', password='StrongPass!123', role=User.Role.MANAGER)
        log = log_audit_event(
            user,
            action='UPDATE',
            entity_type='UsdtSale',
            entity_id=42,
            summary='Updated reference',
            before_data={'reference': 'OLD'},
            after_data={'reference': 'NEW'},
        )
        self.assertEqual(AuditLog.objects.count(), 1)
        self.assertEqual(log.actor, user)
        self.assertEqual(log.after_data['reference'], 'NEW')
