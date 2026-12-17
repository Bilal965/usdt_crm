from rest_framework import viewsets
from apps.accounts.permissions import IsOperatorOrAbove
from .models import Client
from .serializers import ClientSerializer


class ClientViewSet(viewsets.ModelViewSet):
    queryset = Client.objects.all().order_by('name')
    serializer_class = ClientSerializer
    permission_classes = [IsOperatorOrAbove]
    search_fields = ['name', 'client_code', 'phone', 'email']
    filterset_fields = ['is_active']
