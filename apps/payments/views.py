from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from apps.accounts.models import User
from apps.accounts.permissions import role_required
from apps.audit.models import AuditLog
from apps.audit.services import log_audit_event
from .forms import PaymentRecordForm
from .models import PaymentRecord

ALLOWED_SORT_FIELDS = {
    'payment_datetime',
    '-payment_datetime',
    'payment_amount',
    '-payment_amount',
    'fintech_company',
    '-fintech_company',
    'id',
    '-id',
}


@login_required
def payment_list_view(request):
    qs = PaymentRecord.objects.select_related('client').all()
    q = request.GET.get('q', '').strip()
    fintech = request.GET.get('fintech', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    payment_status = request.GET.get('payment_status', '').strip()
    matching_status = request.GET.get('matching_status', '').strip()
    amt_min = request.GET.get('amt_min', '').strip()
    amt_max = request.GET.get('amt_max', '').strip()
    flagged = request.GET.get('flagged', '').strip()
    sort = request.GET.get('sort', '-payment_datetime').strip()

    if q:
        qs = qs.filter(
            Q(client__name__icontains=q)
            | Q(client_name_raw__icontains=q)
            | Q(reference_number__icontains=q)
            | Q(bank_details__icontains=q)
            | Q(remarks__icontains=q)
        )
    if fintech:
        qs = qs.filter(fintech_company=fintech)
    if date_from:
        qs = qs.filter(payment_datetime__date__gte=date_from)
    if date_to:
        qs = qs.filter(payment_datetime__date__lte=date_to)
    if payment_status:
        qs = qs.filter(payment_status=payment_status)
    if matching_status:
        qs = qs.filter(matching_status=matching_status)
    if amt_min:
        qs = qs.filter(payment_amount__gte=amt_min)
    if amt_max:
        qs = qs.filter(payment_amount__lte=amt_max)
    if flagged == '1':
        qs = qs.filter(is_flagged=True)

    if sort in ALLOWED_SORT_FIELDS:
        qs = qs.order_by(sort, '-id')
    else:
        qs = qs.order_by('-payment_datetime', '-id')

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'payments/list.html',
        {
            'page_obj': page_obj,
            'fintech_choices': PaymentRecord.FintechCompany.choices,
            'payment_statuses': PaymentRecord.PaymentStatus.choices,
            'matching_statuses': PaymentRecord.MatchingStatus.choices,
            'filters': request.GET,
        },
    )


@login_required
def payment_detail_view(request, pk):
    payment = get_object_or_404(PaymentRecord.objects.select_related('client', 'import_batch'), pk=pk)
    matches = payment.matches.select_related('sale', 'confirmed_by').order_by('-created_at')
    audit_logs = AuditLog.objects.filter(entity_type='PaymentRecord', entity_id=str(payment.pk))[:30]
    return render(
        request,
        'payments/detail.html',
        {
            'payment': payment,
            'matches': matches,
            'audit_logs': audit_logs,
        },
    )


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def payment_create_view(request):
    if request.method == 'POST':
        form = PaymentRecordForm(request.POST)
        if form.is_valid():
            payment = form.save(commit=False)
            payment.created_by = request.user
            payment.fintech_raw = payment.get_fintech_company_display()
            payment.save()
            log_audit_event(
                request,
                action='CREATE',
                entity_type='PaymentRecord',
                entity_id=payment.pk,
                summary=f'Created payment #{payment.pk} ({payment.get_fintech_company_display()}, {payment.payment_amount})',
                after_data={
                    'client': payment.display_client,
                    'fintech_company': payment.fintech_company,
                    'payment_amount': payment.payment_amount,
                    'reference_number': payment.reference_number,
                },
            )
            from apps.reconciliation.engine import run_matching_engine
            match_res = run_matching_engine(actor=request.user)
            if match_res.get('auto_confirmed'):
                messages.success(
                    request,
                    f"Payment #{payment.pk} created and auto-matched ({match_res['auto_confirmed']} FIFO allocation(s) applied).",
                )
            else:
                messages.success(request, f'Payment #{payment.pk} created.')
            return redirect('payments:detail', pk=payment.pk)
    else:
        form = PaymentRecordForm()
    return render(request, 'payments/form.html', {'form': form, 'title': 'Add Payment Record'})


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def payment_edit_view(request, pk):
    payment = get_object_or_404(PaymentRecord, pk=pk)
    before = {
        'client': payment.display_client,
        'fintech_company': payment.fintech_company,
        'payment_amount': payment.payment_amount,
        'reference_number': payment.reference_number,
        'payment_status': payment.payment_status,
        'remarks': payment.remarks,
    }
    if request.method == 'POST':
        form = PaymentRecordForm(request.POST, instance=payment)
        if form.is_valid():
            updated = form.save()
            log_audit_event(
                request,
                action='UPDATE',
                entity_type='PaymentRecord',
                entity_id=updated.pk,
                summary=f'Updated payment #{updated.pk}',
                before_data=before,
                after_data={
                    'client': updated.display_client,
                    'fintech_company': updated.fintech_company,
                    'payment_amount': updated.payment_amount,
                    'reference_number': updated.reference_number,
                    'payment_status': updated.payment_status,
                    'remarks': updated.remarks,
                },
            )
            messages.success(request, f'Payment #{updated.pk} updated.')
            return redirect('payments:detail', pk=updated.pk)
    else:
        form = PaymentRecordForm(instance=payment)
    return render(
        request,
        'payments/form.html',
        {'form': form, 'title': f'Edit Payment #{payment.pk}', 'payment': payment},
    )
