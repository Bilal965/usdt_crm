from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.db.models.functions import Coalesce
from apps.sales.models import normalize_reference


def normalize_fintech_company(raw_value: str) -> str:
    val = (raw_value or '').strip()
    if not val:
        return PaymentRecord.FintechCompany.UNSPECIFIED
    low = val.lower()
    if 'airtel' in low or low == 'apb':
        return PaymentRecord.FintechCompany.AIRTEL
    if 'finopay' in low or 'fino' in low:
        return PaymentRecord.FintechCompany.FINOPAY
    if 'nsdl' in low:
        return PaymentRecord.FintechCompany.NSDL
    if 'spice' in low:
        return PaymentRecord.FintechCompany.SPICE_MONEY
    return PaymentRecord.FintechCompany.OTHER


class PaymentRecord(models.Model):
    class FintechCompany(models.TextChoices):
        AIRTEL = 'AIRTEL', 'Airtel'
        FINOPAY = 'FINOPAY', 'Finopay'
        NSDL = 'NSDL', 'NSDL'
        SPICE_MONEY = 'SPICE_MONEY', 'Spice Money'
        OTHER = 'OTHER', 'Other / Unrecognized'
        UNSPECIFIED = 'UNSPECIFIED', 'Unspecified / Missing'

    class PaymentStatus(models.TextChoices):
        RECEIVED = 'RECEIVED', 'Received'
        PENDING = 'PENDING', 'Pending'
        FAILED = 'FAILED', 'Failed'
        REVERSED = 'REVERSED', 'Reversed'
        FLAGGED = 'FLAGGED', 'Flagged for Review'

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
        related_name='payments',
    )
    client_name_raw = models.CharField(max_length=200, blank=True, db_index=True)
    payment_datetime = models.DateTimeField(null=True, blank=True, db_index=True)
    fintech_company = models.CharField(
        max_length=20,
        choices=FintechCompany.choices,
        default=FintechCompany.UNSPECIFIED,
        db_index=True,
    )
    fintech_raw = models.CharField(max_length=120, blank=True)
    reference_number = models.CharField(max_length=128, blank=True, db_index=True)
    reference_normalized = models.CharField(max_length=128, blank=True, db_index=True)
    payment_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    payment_status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.RECEIVED,
        db_index=True,
    )
    matching_status = models.CharField(
        max_length=25,
        choices=MatchingStatus.choices,
        default=MatchingStatus.UNMATCHED,
        db_index=True,
    )
    bank_details = models.TextField(blank=True)
    remarks = models.TextField(blank=True)

    # Data Integrity & Traceability
    original_row_data = models.JSONField(default=dict, blank=True)
    source_filename = models.CharField(max_length=255, blank=True)
    source_row_number = models.PositiveIntegerField(null=True, blank=True)
    import_batch = models.ForeignKey(
        'imports.ImportBatch',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='imported_payments',
    )
    row_hash = models.CharField(max_length=64, blank=True, db_index=True)
    validation_flags = models.JSONField(default=list, blank=True)
    is_flagged = models.BooleanField(default=False, db_index=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_payments',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-payment_datetime', '-id']

    def save(self, *args, **kwargs):
        self.reference_normalized = normalize_reference(self.reference_number)
        if not self.fintech_raw and self.fintech_company not in (
            self.FintechCompany.OTHER,
            self.FintechCompany.UNSPECIFIED,
        ):
            self.fintech_raw = self.get_fintech_company_display()
        super().save(*args, **kwargs)

    @property
    def confirmed_matched_amount(self) -> Decimal:
        agg = self.matches.filter(is_confirmed=True).aggregate(
            total=Coalesce(Sum('matched_amount'), Decimal('0.00'))
        )
        return agg['total']

    @property
    def unallocated_amount(self) -> Decimal:
        if self.payment_amount is None:
            return Decimal('0.00')
        diff = self.payment_amount - self.confirmed_matched_amount
        return diff if diff > Decimal('0.00') else Decimal('0.00')

    @property
    def display_client(self) -> str:
        if self.client:
            return self.client.name
        return self.client_name_raw or ''

    def __str__(self) -> str:
        return f'Payment #{self.pk} ({self.get_fintech_company_display()} - {self.payment_amount or "?"})'
