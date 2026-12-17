from decimal import Decimal
from django.db.models import Count, Sum
from django.db.models.functions import Coalesce


def get_client_metrics(client, date_from=None, date_to=None):
    """Calculate client KPIs directly from database records."""
    sales_qs = client.sales.all()
    payments_qs = client.payments.all()

    if date_from:
        sales_qs = sales_qs.filter(transaction_date__gte=date_from)
        payments_qs = payments_qs.filter(payment_datetime__date__gte=date_from)
    if date_to:
        sales_qs = sales_qs.filter(transaction_date__lte=date_to)
        payments_qs = payments_qs.filter(payment_datetime__date__lte=date_to)

    sales_agg = sales_qs.aggregate(
        total_usdt=Coalesce(Sum('usdt_quantity'), Decimal('0')),
        total_sales_value=Coalesce(Sum('total_amount'), Decimal('0')),
        sales_count=Count('id'),
    )
    pay_agg = payments_qs.aggregate(
        total_payments=Coalesce(Sum('payment_amount'), Decimal('0')),
        payments_count=Count('id'),
    )

    from apps.reconciliation.models import TransactionMatch

    matches_qs = TransactionMatch.objects.filter(sale__in=sales_qs, is_confirmed=True)
    match_agg = matches_qs.aggregate(
        matched_amount=Coalesce(Sum('matched_amount'), Decimal('0')),
        matched_count=Count('id'),
    )

    total_sales_value = sales_agg['total_sales_value']
    total_payments_received = pay_agg['total_payments']
    outstanding_balance = total_sales_value - total_payments_received

    return {
        'total_usdt_purchased': sales_agg['total_usdt'],
        'total_sale_value': total_sales_value,
        'sales_count': sales_agg['sales_count'],
        'total_payments_received': total_payments_received,
        'payments_count': pay_agg['payments_count'],
        'matched_transactions_count': match_agg['matched_count'],
        'total_matched_amount': match_agg['matched_amount'],
        'outstanding_balance': outstanding_balance,
    }
