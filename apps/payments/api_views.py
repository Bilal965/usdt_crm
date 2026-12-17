from rest_framework import viewsets
from apps.accounts.permissions import IsOperatorOrAbove
from .models import PaymentRecord
from .serializers import PaymentRecordSerializer


class PaymentRecordViewSet(viewsets.ModelViewSet):
    queryset = PaymentRecord.objects.select_related('client').all()
    serializer_class = PaymentRecordSerializer
    permission_classes = [IsOperatorOrAbove]
    search_fields = ['client__name', 'client_name_raw', 'reference_number', 'bank_details', 'remarks']
    filterset_fields = ['fintech_company', 'payment_status', 'matching_status', 'is_flagged', 'client']
    ordering_fields = ['payment_datetime', 'payment_amount', 'id']
