from rest_framework import viewsets
from apps.accounts.permissions import IsOperatorOrAbove
from .models import UsdtSale
from .serializers import UsdtSaleSerializer


class UsdtSaleViewSet(viewsets.ModelViewSet):
    queryset = UsdtSale.objects.select_related('client').all()
    serializer_class = UsdtSaleSerializer
    permission_classes = [IsOperatorOrAbove]
    search_fields = ['client__name', 'client_name_raw', 'reference_number', 'remarks']
    filterset_fields = ['payment_status', 'matching_status', 'is_flagged', 'transaction_date', 'client']
    ordering_fields = ['transaction_date', 'usdt_quantity', 'total_amount', 'id']
