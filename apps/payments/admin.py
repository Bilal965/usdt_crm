from django.contrib import admin
from .models import PaymentRecord


@admin.register(PaymentRecord)
class PaymentRecordAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'payment_datetime',
        'fintech_company',
        'display_client',
        'reference_number',
        'payment_amount',
        'payment_status',
        'matching_status',
        'is_flagged',
    )
    list_filter = ('fintech_company', 'payment_status', 'matching_status', 'is_flagged')
    search_fields = ('client__name', 'client_name_raw', 'reference_number', 'bank_details', 'remarks')
    readonly_fields = ('original_row_data', 'source_filename', 'source_row_number', 'row_hash', 'validation_flags')
