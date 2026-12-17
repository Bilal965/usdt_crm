from django.contrib import admin
from .models import ImportBatch


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'original_filename',
        'file_type',
        'total_rows',
        'imported_count',
        'duplicate_count',
        'flagged_count',
        'rejected_count',
        'status',
        'created_at',
    )
    list_filter = ('file_type', 'status')
    readonly_fields = ('file_sha256', 'headers_json', 'column_mapping_json', 'error_report_json')
