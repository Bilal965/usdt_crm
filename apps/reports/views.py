from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from apps.audit.services import log_audit_event
from apps.clients.models import Client
from apps.payments.models import PaymentRecord
from .services import build_report_dataset, render_excel_bytes, render_pdf_bytes

REPORT_TYPES = [
    ('daily_sales', 'Daily Sales Report'),
    ('monthly_sales', 'Monthly Sales Report'),
    ('fintech_payments', 'Fintech-Company-Wise Payment Report'),
    ('matched', 'Matched Transactions Report'),
    ('unmatched', 'Unmatched Transactions Report'),
    ('pending_payments', 'Pending Payment Report'),
    ('client_statement', 'Client-Wise Transaction Statement (Clean Client-Facing)'),
]


@login_required
def reports_index_view(request):
    clients = Client.objects.filter(is_active=True).order_by('name')
    preview_dataset = None

    report_type = request.GET.get('report_type', '').strip()
    date_from = request.GET.get('date_from', '').strip() or None
    date_to = request.GET.get('date_to', '').strip() or None
    client_id = request.GET.get('client_id', '').strip() or None
    fintech = request.GET.get('fintech', '').strip() or None

    if report_type:
        try:
            preview_dataset = build_report_dataset(
                report_type,
                date_from=date_from,
                date_to=date_to,
                client_id=client_id,
                fintech=fintech,
            )
        except Exception as exc:
            messages.error(request, str(exc))

    return render(
        request,
        'reports/index.html',
        {
            'report_types': REPORT_TYPES,
            'clients': clients,
            'fintech_choices': PaymentRecord.FintechCompany.choices,
            'preview': preview_dataset,
            'selected': request.GET,
        },
    )


@login_required
def report_download_view(request):
    report_type = request.GET.get('report_type', 'daily_sales').strip()
    fmt = request.GET.get('format', 'pdf').strip().lower()
    date_from = request.GET.get('date_from', '').strip() or None
    date_to = request.GET.get('date_to', '').strip() or None
    client_id = request.GET.get('client_id', '').strip() or None
    fintech = request.GET.get('fintech', '').strip() or None

    try:
        dataset = build_report_dataset(
            report_type,
            date_from=date_from,
            date_to=date_to,
            client_id=client_id,
            fintech=fintech,
        )
    except Exception as exc:
        messages.error(request, str(exc))
        return redirect('reports:index')

    log_audit_event(
        request,
        action='EXPORT',
        entity_type='Report',
        entity_id=report_type,
        summary=f'Downloaded {report_type} report as {fmt.upper()}',
    )

    if fmt == 'excel':
        content = render_excel_bytes(dataset)
        response = HttpResponse(
            content,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = f'attachment; filename="{report_type}.xlsx"'
        return response

    content = render_pdf_bytes(dataset)
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{report_type}.pdf"'
    return response
