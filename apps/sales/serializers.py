from rest_framework import serializers
from .models import UsdtSale


class UsdtSaleSerializer(serializers.ModelSerializer):
    client_display = serializers.CharField(source='display_client', read_only=True)
    confirmed_paid_amount = serializers.DecimalField(max_digits=18, decimal_places=2, read_only=True)
    pending_amount = serializers.DecimalField(max_digits=18, decimal_places=2, read_only=True)

    class Meta:
        model = UsdtSale
        fields = [
            'id',
            'client',
            'client_display',
            'client_name_raw',
            'client_identifier',
            'transaction_date',
            'usdt_quantity',
            'selling_rate',
            'total_amount',
            'reference_number',
            'fintech_company',
            'payment_status',
            'matching_status',
            'confirmed_paid_amount',
            'pending_amount',
            'remarks',
            'is_flagged',
            'validation_flags',
            'source_filename',
            'source_row_number',
            'created_at',
            'updated_at',
        ]
