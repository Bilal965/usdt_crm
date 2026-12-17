from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from apps.accounts.models import User
from apps.accounts.permissions import role_required
from apps.audit.models import AuditLog
from apps.audit.services import log_audit_event
from .forms import UsdtSaleForm
from .models import UsdtSale

ALLOWED_SORT_FIELDS = {
    'transaction_date',
    '-transaction_date',
    'usdt_quantity',
    '-usdt_quantity',
    'total_amount',
    '-total_amount',
    'client_name_raw',
    '-client_name_raw',
    'id',
    '-id',
}


@login_required
def sale_list_view(request):
    qs = UsdtSale.objects.select_related('client').all()
    q = request.GET.get('q', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    payment_status = request.GET.get('payment_status', '').strip()
    matching_status = request.GET.get('matching_status', '').strip()
    fintech = request.GET.get('fintech', '').strip()
    usdt_min = request.GET.get('usdt_min', '').strip()
    usdt_max = request.GET.get('usdt_max', '').strip()
    flagged = request.GET.get('flagged', '').strip()
    sort = request.GET.get('sort', '-transaction_date').strip()

    if q:
        qs = qs.filter(
            Q(client__name__icontains=q)
            | Q(client_name_raw__icontains=q)
            | Q(client_identifier__icontains=q)
            | Q(reference_number__icontains=q)
            | Q(remarks__icontains=q)
        )
    if date_from:
        qs = qs.filter(transaction_date__gte=date_from)
    if date_to:
        qs = qs.filter(transaction_date__lte=date_to)
    if payment_status:
        qs = qs.filter(payment_status=payment_status)
    if matching_status:
        qs = qs.filter(matching_status=matching_status)
    if fintech:
        qs = qs.filter(fintech_company__iexact=fintech)
    if usdt_min:
        qs = qs.filter(usdt_quantity__gte=usdt_min)
    if usdt_max:
        qs = qs.filter(usdt_quantity__lte=usdt_max)
    if flagged == '1':
        qs = qs.filter(is_flagged=True)

    if sort in ALLOWED_SORT_FIELDS:
        qs = qs.order_by(sort, '-id')
    else:
        qs = qs.order_by('-transaction_date', '-id')

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'sales/list.html',
        {
            'page_obj': page_obj,
            'payment_statuses': UsdtSale.PaymentStatus.choices,
            'matching_statuses': UsdtSale.MatchingStatus.choices,
            'filters': request.GET,
        },
    )


@login_required
def sale_detail_view(request, pk):
    sale = get_object_or_404(UsdtSale.objects.select_related('client', 'import_batch'), pk=pk)
    matches = sale.matches.select_related('payment', 'confirmed_by').order_by('-created_at')
    audit_logs = AuditLog.objects.filter(entity_type='UsdtSale', entity_id=str(sale.pk))[:30]
    return render(
        request,
        'sales/detail.html',
        {
            'sale': sale,
            'matches': matches,
            'audit_logs': audit_logs,
        },
    )


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def sale_create_view(request):
    if request.method == 'POST':
        form = UsdtSaleForm(request.POST)
        if form.is_valid():
            sale = form.save(commit=False)
            sale.created_by = request.user
            sale.save()
            log_audit_event(
                request,
                action='CREATE',
                entity_type='UsdtSale',
                entity_id=sale.pk,
                summary=f'Created CRYPPY sale #{sale.pk} ({sale.display_client}, {sale.usdt_quantity} CRYPPY)',
                after_data={
                    'client': sale.display_client,
                    'transaction_date': sale.transaction_date,
                    'usdt_quantity': sale.usdt_quantity,
                    'total_amount': sale.total_amount,
                    'reference_number': sale.reference_number,
                },
            )
            from apps.reconciliation.engine import run_matching_engine
            match_res = run_matching_engine(actor=request.user)
            if match_res.get('auto_confirmed'):
                messages.success(
                    request,
                    f"CRYPPY Sale #{sale.pk} created and auto-matched ({match_res['auto_confirmed']} match(es) applied).",
                )
            else:
                messages.success(request, f'CRYPPY Sale #{sale.pk} created.')
            return redirect('sales:detail', pk=sale.pk)
    else:
        form = UsdtSaleForm()
    return render(request, 'sales/form.html', {'form': form, 'title': 'Add CRYPPY Sale'})


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def sale_edit_view(request, pk):
    sale = get_object_or_404(UsdtSale, pk=pk)
    before = {
        'client': sale.display_client,
        'transaction_date': sale.transaction_date,
        'usdt_quantity': sale.usdt_quantity,
        'selling_rate': sale.selling_rate,
        'total_amount': sale.total_amount,
        'reference_number': sale.reference_number,
        'payment_status': sale.payment_status,
        'remarks': sale.remarks,
    }
    if request.method == 'POST':
        form = UsdtSaleForm(request.POST, instance=sale)
        if form.is_valid():
            updated = form.save()
            log_audit_event(
                request,
                action='UPDATE',
                entity_type='UsdtSale',
                entity_id=updated.pk,
                summary=f'Updated CRYPPY sale #{updated.pk}',
                before_data=before,
                after_data={
                    'client': updated.display_client,
                    'transaction_date': updated.transaction_date,
                    'usdt_quantity': updated.usdt_quantity,
                    'selling_rate': updated.selling_rate,
                    'total_amount': updated.total_amount,
                    'reference_number': updated.reference_number,
                    'payment_status': updated.payment_status,
                    'remarks': updated.remarks,
                },
            )
            messages.success(request, f'CRYPPY Sale #{updated.pk} updated.')
            return redirect('sales:detail', pk=updated.pk)
    else:
        form = UsdtSaleForm(instance=sale)
    return render(request, 'sales/form.html', {'form': form, 'title': f'Edit CRYPPY Sale #{sale.pk}', 'sale': sale})
