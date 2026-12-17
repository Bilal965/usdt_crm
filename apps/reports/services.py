from decimal import Decimal
from io import BytesIO
from django.db.models import Count, Sum
from django.db.models.functions import Coalesce, TruncMonth
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from apps.clients.models import Client
from apps.clients.services import get_client_metrics
from apps.payments.models import PaymentRecord
from apps.reconciliation.models import TransactionMatch
from apps.sales.models import UsdtSale


def _date_filter_sales(qs, date_from, date_to):
    if date_from:
        qs = qs.filter(transaction_date__gte=date_from)
    if date_to:
        qs = qs.filter(transaction_date__lte=date_to)
    return qs


def _date_filter_payments(qs, date_from, date_to):
    if date_from:
        qs = qs.filter(payment_datetime__date__gte=date_from)
    if date_to:
        qs = qs.filter(payment_datetime__date__lte=date_to)
    return qs


def build_report_dataset(report_type: str, date_from=None, date_to=None, client_id=None, fintech=None):
    """Build structured title, summary pairs, headers, and rows for PDF/Excel export."""
    if report_type == 'daily_sales':
        qs = _date_filter_sales(UsdtSale.objects.filter(transaction_date__isnull=False), date_from, date_to)
        rows_qs = (
            qs.values('transaction_date')
            .annotate(
                txns=Count('id'),
                usdt=Coalesce(Sum('usdt_quantity'), Decimal('0')),
                total_val=Coalesce(Sum('total_amount'), Decimal('0')),
            )
            .order_by('-transaction_date')
        )
        headers = ['Date', 'Transactions', 'Total CRYPPY Sold', 'Total Sale Value']
        rows = [[str(r['transaction_date']), r['txns'], str(r['usdt']), str(r['total_val'])] for r in rows_qs]
        return {'title': 'Daily CRYPPY Sales Report', 'subtitle': f'Period: {date_from or "All"} to {date_to or "All"}', 'summary': [], 'headers': headers, 'rows': rows}

    if report_type == 'monthly_sales':
        qs = _date_filter_sales(UsdtSale.objects.filter(transaction_date__isnull=False), date_from, date_to)
        rows_qs = (
            qs.annotate(month=TruncMonth('transaction_date'))
            .values('month')
            .annotate(
                txns=Count('id'),
                usdt=Coalesce(Sum('usdt_quantity'), Decimal('0')),
                total_val=Coalesce(Sum('total_amount'), Decimal('0')),
            )
            .order_by('-month')
        )
        headers = ['Month', 'Transactions', 'Total CRYPPY Sold', 'Total Sale Value']
        rows = [[r['month'].strftime('%Y-%m') if r['month'] else '', r['txns'], str(r['usdt']), str(r['total_val'])] for r in rows_qs]
        return {'title': 'Monthly CRYPPY Sales Report', 'subtitle': f'Period: {date_from or "All"} to {date_to or "All"}', 'summary': [], 'headers': headers, 'rows': rows}

    if report_type == 'fintech_payments':
        qs = _date_filter_payments(PaymentRecord.objects.all(), date_from, date_to)
        if fintech:
            qs = qs.filter(fintech_company=fintech)
        headers = ['Fintech Company', 'Payment Date', 'Client', 'Reference', 'Amount', 'Payment Status', 'Matching Status']
        rows = [
            [
                p.get_fintech_company_display(),
                p.payment_datetime.strftime('%Y-%m-%d %H:%M') if p.payment_datetime else '',
                p.display_client,
                p.reference_number,
                str(p.payment_amount or ''),
                p.get_payment_status_display(),
                p.get_matching_status_display(),
            ]
            for p in qs.select_related('client').order_by('fintech_company', '-payment_datetime')
        ]
        return {'title': 'Fintech-Company-Wise Payment Report', 'subtitle': f'Period: {date_from or "All"} to {date_to or "All"}', 'summary': [], 'headers': headers, 'rows': rows}

    if report_type == 'matched':
        qs = TransactionMatch.objects.filter(is_confirmed=True).select_related('sale', 'sale__client', 'payment', 'payment__client')
        if date_from:
            qs = qs.filter(sale__transaction_date__gte=date_from)
        if date_to:
            qs = qs.filter(sale__transaction_date__lte=date_to)
        headers = ['Sale Date', 'Client', 'Sale Ref', 'CRYPPY Sold', 'Fintech', 'Payment Ref', 'Matched Amount', 'Status']
        rows = [
            [
                str(m.sale.transaction_date or ''),
                m.sale.display_client or m.payment.display_client,
                m.sale.reference_number,
                str(m.sale.usdt_quantity or ''),
                m.payment.get_fintech_company_display(),
                m.payment.reference_number,
                str(m.matched_amount),
                m.get_match_status_display(),
            ]
            for m in qs.order_by('-sale__transaction_date', '-id')
        ]
        return {'title': 'Matched Transactions Report', 'subtitle': f'Period: {date_from or "All"} to {date_to or "All"}', 'summary': [], 'headers': headers, 'rows': rows}

    if report_type == 'unmatched':
        sales_qs = _date_filter_sales(
            UsdtSale.objects.filter(matching_status=UsdtSale.MatchingStatus.UNMATCHED).select_related('client'),
            date_from,
            date_to,
        )
        pay_qs = _date_filter_payments(
            PaymentRecord.objects.filter(matching_status=PaymentRecord.MatchingStatus.UNMATCHED).select_related('client'),
            date_from,
            date_to,
        )
        headers = ['Record Type', 'Date', 'Client', 'Fintech', 'Reference', 'CRYPPY Qty', 'Amount', 'Status']
        rows = []
        for s in sales_qs:
            rows.append(['Unmatched Sale', str(s.transaction_date or ''), s.display_client, s.fintech_company, s.reference_number, str(s.usdt_quantity or ''), str(s.total_amount or ''), s.get_matching_status_display()])
        for p in pay_qs:
            rows.append(['Unmatched Payment', p.payment_datetime.strftime('%Y-%m-%d %H:%M') if p.payment_datetime else '', p.display_client, p.get_fintech_company_display(), p.reference_number, '', str(p.payment_amount or ''), p.get_matching_status_display()])
        return {'title': 'Unmatched Transactions Report', 'subtitle': f'Period: {date_from or "All"} to {date_to or "All"}', 'summary': [], 'headers': headers, 'rows': rows}

    if report_type == 'pending_payments':
        sales_qs = _date_filter_sales(
            UsdtSale.objects.filter(
                payment_status__in=[
                    UsdtSale.PaymentStatus.UNPAID,
                    UsdtSale.PaymentStatus.PARTIAL,
                    UsdtSale.PaymentStatus.PENDING_VERIFICATION,
                ]
            ).select_related('client'),
            date_from,
            date_to,
        )
        headers = ['Sale Date', 'Client', 'Reference', 'CRYPPY Sold', 'Total Sale Amt', 'Confirmed Paid', 'Pending Amt', 'Payment Status']
        rows = [
            [
                str(s.transaction_date or ''),
                s.display_client,
                s.reference_number,
                str(s.usdt_quantity or ''),
                str(s.total_amount or ''),
                str(s.confirmed_paid_amount),
                str(s.pending_amount),
                s.get_payment_status_display(),
            ]
            for s in sales_qs
        ]
        return {'title': 'Pending Payment Report', 'subtitle': f'Period: {date_from or "All"} to {date_to or "All"}', 'summary': [], 'headers': headers, 'rows': rows}

    if report_type == 'client_statement':
        if not client_id:
            raise ValueError('A specific client must be selected for a client statement.')
        client = Client.objects.get(pk=client_id)
        metrics = get_client_metrics(client, date_from=date_from, date_to=date_to)

        # Clean client-facing statement: ONLY this client's transactions, NO internal notes/flags/other clients.
        sales_qs = _date_filter_sales(client.sales.all(), date_from, date_to).order_by('transaction_date', 'id')
        pay_qs = _date_filter_payments(client.payments.all(), date_from, date_to).order_by('payment_datetime', 'id')

        summary = [
            ('Client Name', client.name),
            ('Client Code', client.client_code or '—'),
            ('Total CRYPPY Purchased', str(metrics['total_usdt_purchased'])),
            ('Total Sale Value', str(metrics['total_sale_value'])),
            ('Total Payments Received', str(metrics['total_payments_received'])),
            ('Outstanding Balance', str(metrics['outstanding_balance'])),
        ]
        headers = ['Date', 'Type', 'Fintech Channel', 'Reference', 'CRYPPY Quantity', 'Sale / Payment Amount', 'Status']
        rows = []
        for s in sales_qs:
            rows.append([
                str(s.transaction_date or ''),
                'CRYPPY Purchase',
                s.fintech_company or '—',
                s.reference_number or '—',
                str(s.usdt_quantity or ''),
                str(s.total_amount or ''),
                s.get_payment_status_display(),
            ])
        for p in pay_qs:
            rows.append([
                p.payment_datetime.strftime('%Y-%m-%d %H:%M') if p.payment_datetime else '',
                'Payment Received',
                p.get_fintech_company_display(),
                p.reference_number or '—',
                '',
                str(p.payment_amount or ''),
                p.get_payment_status_display(),
            ])
        rows.sort(key=lambda r: r[0])
        return {
            'title': f'Client Account Statement — {client.name}',
            'subtitle': f'Statement Period: {date_from or "Inception"} to {date_to or "Current"}',
            'summary': summary,
            'headers': headers,
            'rows': rows,
        }

    raise ValueError(f'Unknown report type: {report_type}')


def render_excel_bytes(dataset: dict) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = 'Report'

    title_font = Font(bold=True, size=14)
    header_fill = PatternFill(start_color='1E3A8A', end_color='1E3A8A', fill_type='solid')
    header_font = Font(bold=True, color='FFFFFF')

    ws.append([dataset['title']])
    ws['A1'].font = title_font
    ws.append([dataset['subtitle']])
    ws.append([])

    if dataset['summary']:
        for label, val in dataset['summary']:
            ws.append([label, val])
        ws.append([])

    ws.append(dataset['headers'])
    header_row_idx = ws.max_row
    for cell in ws[header_row_idx]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='left')

    for row in dataset['rows']:
        ws.append(row)

    for col in ws.columns:
        max_len = max((len(str(cell.value or '')) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 40)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_pdf_bytes(dataset: dict) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=28, rightMargin=28, topMargin=28, bottomMargin=28)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph(dataset['title'], styles['Title']),
        Paragraph(dataset['subtitle'], styles['Normal']),
        Spacer(1, 12),
    ]

    if dataset['summary']:
        summary_data = [[k, v] for k, v in dataset['summary']]
        st = Table(summary_data, colWidths=[160, 220])
        st.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#F1F5F9')),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('PADDING', (0, 0), (-1, -1), 5),
        ]))
        elements.append(st)
        elements.append(Spacer(1, 14))

    table_data = [dataset['headers']] + (dataset['rows'] if dataset['rows'] else [['No records found'] + [''] * (len(dataset['headers']) - 1)])
    t = Table(table_data, repeatRows=1)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('PADDING', (0, 0), (-1, -1), 5),
    ]))
    elements.append(t)

    doc.build(elements)
    return buf.getvalue()
