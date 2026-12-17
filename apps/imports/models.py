from django.conf import settings
from django.db import models


class ImportBatch(models.Model):
    class FileType(models.TextChoices):
        USDT_SALES = 'USDT_SALES', 'CRYPPY Sales Records'
        PAYMENTS_RECEIVED = 'PAYMENTS_RECEIVED', 'Payments Received Records'

    class Status(models.TextChoices):
        UPLOADED = 'UPLOADED', 'Uploaded (Pending Column Mapping)'
        COMPLETED = 'COMPLETED', 'Imported'
        COMPLETED_WITH_ERRORS = 'COMPLETED_WITH_ERRORS', 'Imported With Flags / Rejections'
        FAILED = 'FAILED', 'Failed'

    file_type = models.CharField(max_length=25, choices=FileType.choices, db_index=True)
    original_file = models.FileField(upload_to='uploads/originals/%Y/%m/')
    original_filename = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64, db_index=True)
    sheet_name = models.CharField(max_length=120, blank=True)
    available_sheets = models.JSONField(default=list, blank=True)
    headers_json = models.JSONField(default=list, blank=True)
    column_mapping_json = models.JSONField(default=dict, blank=True)
    preview_json = models.JSONField(default=list, blank=True)

    total_rows = models.PositiveIntegerField(default=0)
    imported_count = models.PositiveIntegerField(default=0)
    duplicate_count = models.PositiveIntegerField(default=0)
    flagged_count = models.PositiveIntegerField(default=0)
    rejected_count = models.PositiveIntegerField(default=0)
    error_report_json = models.JSONField(default=list, blank=True)
    matching_summary_json = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=30, choices=Status.choices, default=Status.UPLOADED)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='import_batches',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f'Batch #{self.pk}: {self.original_filename} ({self.get_file_type_display()})'
