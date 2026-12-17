from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce, TruncDate, TruncMonth, TruncWeek
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from apps.accounts.models import User
from apps.accounts.permissions import role_required
from apps.payments.models import PaymentRecord
from apps.sales.models import UsdtSale
from .engine import (
    confirm_match,
    create_manual_match,
    reject_match,
    reset_and_rebalance_fifo,
    run_matching_engine,
    unmatch_transaction,
)
from .models import MatchDecisionHistory, TransactionMatch


def compute_dashboard_metrics():
    sales_agg = UsdtSale.objects.aggregate(
        total_usdt_sold=Coalesce(Sum('usdt_quantity'), Decimal('0')),
        total_sales_value=Coalesce(Sum('total_amount'), Decimal('0')),
        total_sales_count=Count('id'),
    )
    pay_agg = PaymentRecord.objects.aggregate(
        total_payments_received=Coalesce(Sum('payment_amount'), Decimal('0')),
        total_payments_count=Count('id'),
    )
    confirmed_matched_amt = TransactionMatch.objects.filter(is_confirmed=True).aggregate(
        total=Coalesce(Sum('matched_amount'), Decimal('0'))
    )['total']

    total_matched_transactions = TransactionMatch.objects.filter(is_confirmed=True).count()
    unmatched_sales_count = UsdtSale.objects.filter(matching_status=UsdtSale.MatchingStatus.UNMATCHED).count()
    unmatched_payments_count = PaymentRecord.objects.filter(matching_status=PaymentRecord.MatchingStatus.UNMATCHED).count()
    partially_matched_count = UsdtSale.objects.filter(
        matching_status__in=[UsdtSale.MatchingStatus.PARTIALLY_MATCHED, UsdtSale.MatchingStatus.UNDERPAID]
    ).count()
    pending_verification_count = TransactionMatch.objects.filter(is_confirmed=False).count()

    # Pending payment amount summed across sales with known total_amount
    pending_payment_amount = Decimal('0.00')
    for sale in UsdtSale.objects.filter(total_amount__isnull=False).annotate(
        paid_sum=Coalesce(
            Sum('matches__matched_amount', filter=Q(matches__is_confirmed=True)),
            Value(0),
            output_field=DecimalField(max_digits=18, decimal_places=2),
        )
    ):
        rem = sale.total_amount - sale.paid_sum
        if rem > Decimal('0'):
            pending_payment_amount += rem

    # Daily, Weekly, Monthly summaries from database records
    daily_sales = list(
        UsdtSale.objects.filter(transaction_date__isnull=False)
        .values('transaction_date')
        .annotate(
            sales_count=Count('id'),
            usdt_total=Coalesce(Sum('usdt_quantity'), Decimal('0')),
            value_total=Coalesce(Sum('total_amount'), Decimal('0')),
        )
        .order_by('-transaction_date')[:14]
    )
    weekly_sales = list(
        UsdtSale.objects.filter(transaction_date__isnull=False)
        .annotate(period=TruncWeek('transaction_date'))
        .values('period')
        .annotate(
            sales_count=Count('id'),
            usdt_total=Coalesce(Sum('usdt_quantity'), Decimal('0')),
            value_total=Coalesce(Sum('total_amount'), Decimal('0')),
        )
        .order_by('-period')[:12]
    )
    monthly_sales = list(
        UsdtSale.objects.filter(transaction_date__isnull=False)
        .annotate(period=TruncMonth('transaction_date'))
        .values('period')
        .annotate(
            sales_count=Count('id'),
            usdt_total=Coalesce(Sum('usdt_quantity'), Decimal('0')),
            value_total=Coalesce(Sum('total_amount'), Decimal('0')),
        )
        .order_by('-period')[:12]
    )

    daily_payments = list(
        PaymentRecord.objects.filter(payment_datetime__isnull=False)
        .annotate(pay_date=TruncDate('payment_datetime'))
        .values('pay_date')
        .annotate(
            payment_count=Count('id'),
            amount_total=Coalesce(Sum('payment_amount'), Decimal('0')),
        )
        .order_by('-pay_date')[:14]
    )

    # Fintech-company-wise summaries
    fintech_rows = []
    for code, label in PaymentRecord.FintechCompany.choices:
        agg = PaymentRecord.objects.filter(fintech_company=code).aggregate(
            txn_count=Count('id'),
            total_amount=Coalesce(Sum('payment_amount'), Decimal('0')),
            matched_count=Count('id', filter=Q(matching_status=PaymentRecord.MatchingStatus.MATCHED)),
            unmatched_count=Count('id', filter=Q(matching_status=PaymentRecord.MatchingStatus.UNMATCHED)),
        )
        if code in (
            PaymentRecord.FintechCompany.AIRTEL,
            PaymentRecord.FintechCompany.FINOPAY,
            PaymentRecord.FintechCompany.NSDL,
            PaymentRecord.FintechCompany.SPICE_MONEY,
        ) or agg['txn_count'] > 0:
            fintech_rows.append({'code': code, 'label': label, **agg})

    return {
        'total_usdt_sold': sales_agg['total_usdt_sold'],
        'total_sales_value': sales_agg['total_sales_value'],
        'total_sales_count': sales_agg['total_sales_count'],
        'total_payments_received': pay_agg['total_payments_received'],
        'total_payments_count': pay_agg['total_payments_count'],
        'confirmed_matched_amount': confirmed_matched_amt,
        'total_matched_transactions': total_matched_transactions,
        'unmatched_sales_count': unmatched_sales_count,
        'unmatched_payments_count': unmatched_payments_count,
        'partially_matched_count': partially_matched_count,
        'pending_verification_count': pending_verification_count,
        'pending_payment_amount': pending_payment_amount,
        'daily_sales': daily_sales,
        'weekly_sales': weekly_sales,
        'monthly_sales': monthly_sales,
        'daily_payments': daily_payments,
        'fintech_summary': fintech_rows,
    }


@login_required
def dashboard_view(request):
    metrics = compute_dashboard_metrics()
    flagged_sales = UsdtSale.objects.filter(is_flagged=True).select_related('client')[:10]
    flagged_payments = PaymentRecord.objects.filter(is_flagged=True).select_related('client')[:10]
    return render(
        request,
        'dashboard/index.html',
        {
            'metrics': metrics,
            'flagged_sales': flagged_sales,
            'flagged_payments': flagged_payments,
        },
    )


@login_required
def review_queue_view(request):
    pending_matches = (
        TransactionMatch.objects.filter(is_confirmed=False)
        .select_related('sale', 'sale__client', 'payment', 'payment__client')
        .order_by('-confidence_score', '-created_at')
    )
    unmatched_sales = (
        UsdtSale.objects.filter(matching_status__in=[UsdtSale.MatchingStatus.UNMATCHED, UsdtSale.MatchingStatus.PARTIALLY_MATCHED])
        .select_related('client')
        .order_by('-transaction_date', '-id')[:100]
    )
    unmatched_payments = (
        PaymentRecord.objects.filter(matching_status__in=[PaymentRecord.MatchingStatus.UNMATCHED, PaymentRecord.MatchingStatus.PARTIALLY_MATCHED])
        .select_related('client')
        .order_by('-payment_datetime', '-id')[:100]
    )
    duplicates = {
        'sales': UsdtSale.objects.filter(matching_status=UsdtSale.MatchingStatus.DUPLICATE)[:50],
        'payments': PaymentRecord.objects.filter(matching_status=PaymentRecord.MatchingStatus.DUPLICATE)[:50],
    }
    return render(
        request,
        'reconciliation/queue.html',
        {
            'pending_matches': pending_matches,
            'unmatched_sales': unmatched_sales,
            'unmatched_payments': unmatched_payments,
            'duplicates': duplicates,
        },
    )


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
@require_POST
def run_matching_view(request):
    result = run_matching_engine(actor=request.user)
    messages.success(
        request,
        f"Matching complete: {result['auto_confirmed']} auto-confirmed, {result['sent_to_review']} sent to manual review.",
    )
    return redirect('reconciliation:queue')


@role_required(User.Role.ADMIN, User.Role.MANAGER)
@require_POST
def rebalance_fifo_view(request):
    result = reset_and_rebalance_fifo(actor=request.user)
    messages.success(
        request,
        f"FIFO rebalance complete: {result['auto_confirmed']} auto-confirmed, {result['sent_to_review']} sent to manual review.",
    )
    return redirect('reconciliation:queue')


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
@require_POST
def confirm_match_view(request, pk):
    notes = request.POST.get('notes', '').strip()
    try:
        match = TransactionMatch.objects.get(pk=pk)
        if match.is_confirmed:
            messages.info(request, f'Match #{pk} was already confirmed.')
            return redirect('reconciliation:queue')
        confirm_match(pk, actor=request.user, notes=notes)
        messages.success(request, f'Match #{pk} confirmed.')
    except TransactionMatch.DoesNotExist:
        messages.info(request, f'Match #{pk} is no longer in the review queue.')
    return redirect('reconciliation:queue')


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
@require_POST
def reject_match_view(request, pk):
    notes = request.POST.get('notes', '').strip()
    try:
        reject_match(pk, actor=request.user, notes=notes)
        messages.info(request, f'Suggested match #{pk} rejected.')
    except TransactionMatch.DoesNotExist:
        messages.info(request, f'Suggested match #{pk} was already removed.')
    return redirect('reconciliation:queue')


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def manual_match_view(request):
    if request.method == 'POST':
        sale_id = request.POST.get('sale_id')
        payment_id = request.POST.get('payment_id')
        matched_amount_raw = request.POST.get('matched_amount', '').strip()
        notes = request.POST.get('notes', '').strip()

        sale = get_object_or_404(UsdtSale, pk=sale_id)
        payment = get_object_or_404(PaymentRecord, pk=payment_id)

        try:
            if matched_amount_raw:
                amt = Decimal(matched_amount_raw)
            else:
                unalloc = payment.unallocated_amount or payment.payment_amount or Decimal('0.00')
                if sale.total_amount is not None and sale.pending_amount > Decimal('0'):
                    amt = min(sale.pending_amount, unalloc)
                else:
                    amt = unalloc
            if amt < Decimal('0'):
                raise ValueError('Matched amount cannot be negative.')
        except Exception:
            messages.error(request, 'Invalid matched amount.')
            return redirect('reconciliation:manual_match')

        create_manual_match(sale.pk, payment.pk, amt, actor=request.user, notes=notes)
        messages.success(request, f'Manually matched Sale #{sale.pk} with Payment #{payment.pk}.')
        return redirect('reconciliation:queue')

    sales = UsdtSale.objects.exclude(matching_status=UsdtSale.MatchingStatus.MATCHED).select_related('client').order_by('-transaction_date', '-id')[:200]
    payments = PaymentRecord.objects.exclude(matching_status=PaymentRecord.MatchingStatus.MATCHED).select_related('client').order_by('-payment_datetime', '-id')[:200]
    return render(request, 'reconciliation/manual_match.html', {'sales': sales, 'payments': payments})


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
@require_POST
def unmatch_view(request, pk):
    notes = request.POST.get('notes', '').strip()
    match = get_object_or_404(TransactionMatch, pk=pk)
    sale_id = match.sale_id
    unmatch_transaction(pk, actor=request.user, notes=notes)
    messages.warning(request, f'Match #{pk} removed.')
    next_url = request.POST.get('next')
    if next_url:
        return redirect(next_url)
    return redirect('sales:detail', pk=sale_id)


@login_required
def match_history_view(request):
    qs = MatchDecisionHistory.objects.select_related('sale', 'payment', 'actor').all()
    paginator = Paginator(qs, 40)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'reconciliation/history.html', {'page_obj': page_obj})
