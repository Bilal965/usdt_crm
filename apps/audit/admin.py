from django.contrib import admin
from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'actor', 'action', 'entity_type', 'entity_id', 'ip_address')
    list_filter = ('action', 'entity_type')
    search_fields = ('summary', 'entity_id', 'actor__username')
    readonly_fields = ('actor', 'action', 'entity_type', 'entity_id', 'summary', 'before_data', 'after_data', 'ip_address', 'created_at')
