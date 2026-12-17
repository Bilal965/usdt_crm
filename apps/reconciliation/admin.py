from django.contrib import admin
from .models import MatchDecisionHistory, TransactionMatch


@admin.register(TransactionMatch)
class TransactionMatchAdmin(admin.ModelAdmin):
    list_display = ('id', 'sale', 'payment', 'matched_amount', 'match_type', 'match_status', 'confidence_score', 'is_confirmed', 'confirmed_by')
    list_filter = ('match_type', 'match_status', 'is_confirmed')
    search_fields = ('sale__reference_number', 'payment__reference_number', 'sale__client_name_raw')


@admin.register(MatchDecisionHistory)
class MatchDecisionHistoryAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'action', 'sale', 'payment', 'previous_status', 'new_status', 'actor')
    list_filter = ('action',)
