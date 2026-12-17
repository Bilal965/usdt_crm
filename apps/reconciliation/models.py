from django.conf import settings
from django.db import models


class TransactionMatch(models.Model):
    class MatchType(models.TextChoices):
        AUTO_EXACT = 'AUTO_EXACT', 'Automatic Exact'
        AUTO_PARTIAL = 'AUTO_PARTIAL', 'Automatic Partial'
        MANUAL = 'MANUAL', 'Manual Match'
        SUGGESTED = 'SUGGESTED', 'Suggested (Needs Verification)'

    class MatchStatus(models.TextChoices):
        MATCHED = 'MATCHED', 'Matched'
        PARTIALLY_MATCHED = 'PARTIALLY_MATCHED', 'Partially Matched'
        PENDING_VERIFICATION = 'PENDING_VERIFICATION', 'Pending Verification'
        DUPLICATE = 'DUPLICATE', 'Duplicate'
        OVERPAID = 'OVERPAID', 'Overpaid'
        UNDERPAID = 'UNDERPAID', 'Underpaid'

    sale = models.ForeignKey(
        'sales.UsdtSale',
        on_delete=models.CASCADE,
        related_name='matches',
    )
    payment = models.ForeignKey(
        'payments.PaymentRecord',
        on_delete=models.CASCADE,
        related_name='matches',
    )
    matched_amount = models.DecimalField(max_digits=18, decimal_places=2)
    match_type = models.CharField(max_length=20, choices=MatchType.choices, default=MatchType.AUTO_EXACT)
    match_status = models.CharField(
        max_length=25,
        choices=MatchStatus.choices,
        default=MatchStatus.PENDING_VERIFICATION,
        db_index=True,
    )
    confidence_score = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    criteria_matched = models.JSONField(default=list, blank=True)
    is_confirmed = models.BooleanField(default=False, db_index=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='confirmed_matches',
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['sale', 'payment'], name='unique_sale_payment_match'),
        ]

    def __str__(self) -> str:
        return f'Match #{self.pk}: Sale #{self.sale_id} <-> Payment #{self.payment_id} ({self.match_status})'


class MatchDecisionHistory(models.Model):
    class Action(models.TextChoices):
        AUTO_MATCH = 'AUTO_MATCH', 'Auto-Matched'
        SUGGESTED = 'SUGGESTED', 'Suggested for Review'
        CONFIRMED = 'CONFIRMED', 'Confirmed'
        REJECTED = 'REJECTED', 'Rejected Suggestion'
        MANUAL_MATCH = 'MANUAL_MATCH', 'Manual Match'
        UNMATCHED = 'UNMATCHED', 'Unmatched'

    sale = models.ForeignKey('sales.UsdtSale', on_delete=models.CASCADE, related_name='match_history')
    payment = models.ForeignKey('payments.PaymentRecord', on_delete=models.CASCADE, related_name='match_history')
    match = models.ForeignKey(
        TransactionMatch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='decision_history',
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    previous_status = models.CharField(max_length=32, blank=True)
    new_status = models.CharField(max_length=32, blank=True)
    notes = models.TextField(blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f'{self.action}: Sale #{self.sale_id} / Payment #{self.payment_id}'
