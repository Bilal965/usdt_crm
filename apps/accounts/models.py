from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = 'ADMIN', 'Administrator'
        MANAGER = 'MANAGER', 'Operations Manager'
        OPERATOR = 'OPERATOR', 'CRM Operator'
        VIEWER = 'VIEWER', 'Read-Only Viewer'

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.OPERATOR,
        db_index=True,
    )
    phone = models.CharField(max_length=30, blank=True)

    @property
    def is_admin_role(self) -> bool:
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def can_edit_records(self) -> bool:
        return self.is_superuser or self.role in (self.Role.ADMIN, self.Role.MANAGER, self.Role.OPERATOR)

    @property
    def can_reconcile(self) -> bool:
        return self.is_superuser or self.role in (self.Role.ADMIN, self.Role.MANAGER, self.Role.OPERATOR)

    @property
    def can_import(self) -> bool:
        return self.is_superuser or self.role in (self.Role.ADMIN, self.Role.MANAGER, self.Role.OPERATOR)

    @property
    def can_manage_users(self) -> bool:
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def can_view_audit(self) -> bool:
        return self.is_superuser or self.role in (self.Role.ADMIN, self.Role.MANAGER)

    def __str__(self) -> str:
        return f'{self.username} ({self.get_role_display()})'
