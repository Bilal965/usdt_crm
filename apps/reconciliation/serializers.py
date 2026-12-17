from rest_framework import serializers
from .models import MatchDecisionHistory, TransactionMatch


class TransactionMatchSerializer(serializers.ModelSerializer):
    sale_reference = serializers.CharField(source='sale.reference_number', read_only=True)
    payment_reference = serializers.CharField(source='payment.reference_number', read_only=True)
    fintech_company = serializers.CharField(source='payment.get_fintech_company_display', read_only=True)

    class Meta:
        model = TransactionMatch
        fields = [
            'id',
            'sale',
            'sale_reference',
            'payment',
            'payment_reference',
            'fintech_company',
            'matched_amount',
            'match_type',
            'match_status',
            'confidence_score',
            'criteria_matched',
            'is_confirmed',
            'confirmed_by',
            'confirmed_at',
            'notes',
            'created_at',
        ]


class MatchDecisionHistorySerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source='actor.username', read_only=True)

    class Meta:
        model = MatchDecisionHistory
        fields = ['id', 'sale', 'payment', 'match', 'action', 'previous_status', 'new_status', 'notes', 'actor_username', 'created_at']
