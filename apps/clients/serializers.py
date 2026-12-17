from rest_framework import serializers
from .models import Client


class ClientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Client
        fields = [
            'id',
            'name',
            'client_code',
            'contact_person',
            'phone',
            'email',
            'is_active',
            'created_at',
            'updated_at',
        ]
