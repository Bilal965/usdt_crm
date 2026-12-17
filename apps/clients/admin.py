from django.contrib import admin
from .models import Client


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ('name', 'client_code', 'phone', 'email', 'is_active', 'created_at')
    search_fields = ('name', 'client_code', 'phone', 'email')
    list_filter = ('is_active',)
