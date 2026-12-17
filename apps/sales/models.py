import re
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.db.models.functions import Coalesce


def normalize_reference(value: str) -> str:
    return re.sub(r'[\s\-_]+', '', (value or '').strip().upper())


class UsdtSale(models.Model):
    class PaymentStatus(models.TextChoices):
        UNPAID = 'UNPAID', 'Unpaid'
        PARTIAL = 'PARTIAL', 'Partially Paid'
        PAID = 'PAID', 'Paid'
        OVERPAID = 'OVERPAID', 'Overpaid'
        PENDING_VERIFICATION = 'PENDING_VERIFICATION', 'Pending Verification'

    class MatchingStatus(models.TextChoices):
        UNMATCHED = 'UNMATCHED', 'Unmatched'
        MATCHED = 'MATCHED', 'Matched'
        PARTIALLY_MATCHED = 'PARTIALLY_MATCHED', 'Partially Matched'
        PENDING_VERIFICATION = 'PENDING_VERIFICATION', 'Pending Verification'
        DUPLICATE = 'DUPLICATE', 'Duplicate'
        OVERPAID = 'OVERPAID', 'Overpaid'
        UNDERPAID = 'UNDERPAID', 'Underpaid'

    client = models.ForeignKey(
        'clients.Client',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sales',
    )
    client_name_raw = models.CharField(max_length=200, blank=True, db_index=True)
    client_identifier = models.CharField(max_length=100, blank=True, db_index=True)
    transaction_date = models.DateField(null=True, blank=True, db_index=True)
    usdt_quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    selling_rate = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    total_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    reference_number = models.CharField(max_length=128, blank=True, db_index=True)
    reference_normalized = models.CharField(max_length=128, blank=True, db_index=True)
    fintech_company = models.CharField(max_length=32, blank=True, db_index=True)
    payment_status = models.CharField(
        max_length=25,
        choices=PaymentStatus.choices,
        default=PaymentStatus.UNPAID,
        db_index=True,
    )
    matching_status = models.CharField(
        max_length=25,
        choices=MatchingStatus.choices,
        default=MatchingStatus.UNMATCHED,
        db_index=True,
    )
    remarks = models.TextField(blank=True)

    # Data Integrity & Traceability (never overwrites original imported row)
    original_row_data = models.JSONField(default=dict, blank=True)
    source_filename = models.CharField(max_length=255, blank=True)
    source_row_number = models.PositiveIntegerField(null=True, blank=True)
    import_batch = models.ForeignKey(
        'imports.ImportBatch',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='imported_sales',
    )
    row_hash = models.CharField(max_length=64, blank=True, db_index=True)
    validation_flags = models.JSONField(default=list, blank=True)
    is_flagged = models.BooleanField(default=False, db_index=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_sales',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-transaction_date', '-id']

    def save(self, *args, **kwargs):
        self.reference_normalized = normalize_reference(self.reference_number)
        super().save(*args, **kwargs)

    @property
    def confirmed_paid_amount(self) -> Decimal:
        agg = self.matches.filter(is_confirmed=True).aggregate(
            total=Coalesce(Sum('matched_amount'), Decimal('0.00'))
        )
        return agg['total']

    @property
    def pending_amount(self) -> Decimal:
        if self.total_amount is None:
            return Decimal('0.00')
        diff = self.total_amount - self.confirmed_paid_amount
        return diff if diff > Decimal('0.00') else Decimal('0.00')

    @property
    def display_client(self) -> str:
        if self.client:
            return self.client.name
        return self.client_name_raw or ''

    def __str__(self) -> str:
        return f'Sale #{self.pk} ({self.display_client or "No Client"} - {self.usdt_quantity or "?"} CRYPPY)'
