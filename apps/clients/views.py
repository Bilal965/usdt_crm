from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from apps.accounts.models import User
from apps.accounts.permissions import role_required
from apps.audit.services import log_audit_event
from .forms import ClientForm
from .models import Client
from .services import get_client_metrics


@login_required
def client_list_view(request):
    q = request.GET.get('q', '').strip()
    qs = Client.objects.annotate(
        total_usdt=Coalesce(Sum('sales__usdt_quantity'), Value(0), output_field=DecimalField()),
        total_sales_amt=Coalesce(Sum('sales__total_amount'), Value(0), output_field=DecimalField()),
        total_paid_amt=Coalesce(Sum('payments__payment_amount'), Value(0), output_field=DecimalField()),
    )
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(client_code__icontains=q) | Q(phone__icontains=q))
    qs = qs.order_by('name')

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'clients/list.html', {'page_obj': page_obj, 'q': q})


@login_required
def client_detail_view(request, pk):
    client = get_object_or_404(Client, pk=pk)
    date_from = request.GET.get('date_from', '').strip() or None
    date_to = request.GET.get('date_to', '').strip() or None

    metrics = get_client_metrics(client, date_from=date_from, date_to=date_to)
    sales_qs = client.sales.all()
    payments_qs = client.payments.all()
    if date_from:
        sales_qs = sales_qs.filter(transaction_date__gte=date_from)
        payments_qs = payments_qs.filter(payment_datetime__date__gte=date_from)
    if date_to:
        sales_qs = sales_qs.filter(transaction_date__lte=date_to)
        payments_qs = payments_qs.filter(payment_datetime__date__lte=date_to)

    from apps.reconciliation.models import TransactionMatch
    matches_qs = (
        TransactionMatch.objects.filter(sale__in=sales_qs)
        .select_related('sale', 'payment')
        .order_by('-is_confirmed', '-created_at')[:100]
    )

    return render(
        request,
        'clients/detail.html',
        {
            'client': client,
            'metrics': metrics,
            'matches': matches_qs,
            'sales': sales_qs.order_by('-transaction_date', '-id')[:100],
            'payments': payments_qs.order_by('-payment_datetime', '-id')[:100],
            'date_from': date_from or '',
            'date_to': date_to or '',
        },
    )


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def client_create_view(request):
    if request.method == 'POST':
        form = ClientForm(request.POST)
        if form.is_valid():
            client = form.save()
            log_audit_event(
                request,
                action='CREATE',
                entity_type='Client',
                entity_id=client.pk,
                summary=f'Created client {client.name}',
                after_data={'name': client.name, 'client_code': client.client_code},
            )
            messages.success(request, f'Client "{client.name}" created.')
            return redirect('clients:detail', pk=client.pk)
    else:
        form = ClientForm()
    return render(request, 'clients/form.html', {'form': form, 'title': 'Add Client'})


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def client_edit_view(request, pk):
    client = get_object_or_404(Client, pk=pk)
    before = {'name': client.name, 'client_code': client.client_code, 'phone': client.phone, 'email': client.email}
    if request.method == 'POST':
        form = ClientForm(request.POST, instance=client)
        if form.is_valid():
            updated = form.save()
            log_audit_event(
                request,
                action='UPDATE',
                entity_type='Client',
                entity_id=updated.pk,
                summary=f'Updated client {updated.name}',
                before_data=before,
                after_data={'name': updated.name, 'client_code': updated.client_code, 'phone': updated.phone, 'email': updated.email},
            )
            messages.success(request, f'Client "{updated.name}" updated.')
            return redirect('clients:detail', pk=updated.pk)
    else:
        form = ClientForm(instance=client)
    return render(request, 'clients/form.html', {'form': form, 'title': f'Edit Client: {client.name}', 'client': client})
