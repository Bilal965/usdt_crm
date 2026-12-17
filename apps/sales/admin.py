from django.contrib import admin
from .models import UsdtSale


@admin.register(UsdtSale)
class UsdtSaleAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'transaction_date',
        'display_client',
        'usdt_quantity',
        'selling_rate',
        'total_amount',
        'reference_number',
        'payment_status',
        'matching_status',
        'is_flagged',
    )
    list_filter = ('payment_status', 'matching_status', 'is_flagged', 'transaction_date')
    search_fields = ('client__name', 'client_name_raw', 'reference_number', 'remarks')
    readonly_fields = ('original_row_data', 'source_filename', 'source_row_number', 'row_hash', 'validation_flags')
