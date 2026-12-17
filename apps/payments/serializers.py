from rest_framework import serializers
from .models import PaymentRecord


class PaymentRecordSerializer(serializers.ModelSerializer):
    client_display = serializers.CharField(source='display_client', read_only=True)
    fintech_display = serializers.CharField(source='get_fintech_company_display', read_only=True)
    confirmed_matched_amount = serializers.DecimalField(max_digits=18, decimal_places=2, read_only=True)

    class Meta:
        model = PaymentRecord
        fields = [
            'id',
            'client',
            'client_display',
            'client_name_raw',
            'payment_datetime',
            'fintech_company',
            'fintech_display',
            'fintech_raw',
            'reference_number',
            'payment_amount',
            'payment_status',
            'matching_status',
            'confirmed_matched_amount',
            'bank_details',
            'remarks',
            'is_flagged',
            'validation_flags',
            'source_filename',
            'source_row_number',
            'created_at',
            'updated_at',
        ]
