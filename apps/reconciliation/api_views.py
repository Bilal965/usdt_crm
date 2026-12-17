from rest_framework import decorators, response, viewsets
from apps.accounts.permissions import IsOperatorOrAbove
from .engine import confirm_match, reject_match, run_matching_engine
from .models import MatchDecisionHistory, TransactionMatch
from .serializers import MatchDecisionHistorySerializer, TransactionMatchSerializer
from .views import compute_dashboard_metrics


class TransactionMatchViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = TransactionMatch.objects.select_related('sale', 'payment', 'confirmed_by').all()
    serializer_class = TransactionMatchSerializer
    permission_classes = [IsOperatorOrAbove]
    filterset_fields = ['match_status', 'match_type', 'is_confirmed']

    @decorators.action(detail=True, methods=['post'])
    def confirm(self, request, pk=None):
        match = confirm_match(int(pk), actor=request.user, notes=request.data.get('notes', ''))
        return response.Response(self.get_serializer(match).data)

    @decorators.action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        reject_match(int(pk), actor=request.user, notes=request.data.get('notes', ''))
        return response.Response({'status': 'rejected'})

    @decorators.action(detail=False, methods=['post'])
    def run_engine(self, request):
        result = run_matching_engine(actor=request.user)
        return response.Response(result)


class MatchHistoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = MatchDecisionHistory.objects.select_related('sale', 'payment', 'actor').all()
    serializer_class = MatchDecisionHistorySerializer


@decorators.api_view(['GET'])
def dashboard_metrics_api(request):
    metrics = compute_dashboard_metrics()
    # Serialize Decimal & date values cleanly
    return response.Response({
        'total_usdt_sold': str(metrics['total_usdt_sold']),
        'total_sales_value': str(metrics['total_sales_value']),
        'total_sales_count': metrics['total_sales_count'],
        'total_payments_received': str(metrics['total_payments_received']),
        'total_payments_count': metrics['total_payments_count'],
        'confirmed_matched_amount': str(metrics['confirmed_matched_amount']),
        'total_matched_transactions': metrics['total_matched_transactions'],
        'unmatched_sales_count': metrics['unmatched_sales_count'],
        'unmatched_payments_count': metrics['unmatched_payments_count'],
        'partially_matched_count': metrics['partially_matched_count'],
        'pending_verification_count': metrics['pending_verification_count'],
        'pending_payment_amount': str(metrics['pending_payment_amount']),
    })
