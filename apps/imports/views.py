from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from apps.accounts.models import User
from apps.accounts.permissions import role_required
from .forms import ExcelUploadForm
from .models import ImportBatch
from .services import (
    PAYMENTS_MAPPING_FIELDS,
    SALES_MAPPING_FIELDS,
    compute_file_sha256,
    execute_import_batch,
    inspect_excel_file,
    suggest_column_mapping,
)


@login_required
def batch_list_view(request):
    batches = ImportBatch.objects.select_related('uploaded_by').all()[:50]
    return render(request, 'imports/batch_list.html', {'batches': batches})


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def upload_view(request):
    if request.method == 'POST':
        form = ExcelUploadForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded_file = form.cleaned_data['original_file']
            sha256 = compute_file_sha256(uploaded_file)

            existing = ImportBatch.objects.filter(
                file_sha256=sha256,
                file_type=form.cleaned_data['file_type'],
                status__in=[ImportBatch.Status.COMPLETED, ImportBatch.Status.COMPLETED_WITH_ERRORS],
            ).first()

            batch = form.save(commit=False)
            batch.original_filename = uploaded_file.name
            batch.file_sha256 = sha256
            batch.uploaded_by = request.user
            batch.save()

            try:
                inspected = inspect_excel_file(batch.original_file.path)
            except Exception as exc:
                batch.status = ImportBatch.Status.FAILED
                batch.error_report_json = [{'row': 0, 'reason': f'Failed to read Excel file: {exc}'}]
                batch.save()
                messages.error(request, f'Could not read Excel file: {exc}')
                return redirect('imports:upload')

            batch.available_sheets = inspected['sheets']
            batch.sheet_name = inspected['selected_sheet']
            batch.headers_json = inspected['headers']
            batch.preview_json = inspected['preview']
            batch.total_rows = inspected['total_rows']
            batch.column_mapping_json = suggest_column_mapping(
                inspected['headers'], batch.file_type, preview_rows=inspected['preview']
            )
            batch.save()

            if existing:
                messages.warning(
                    request,
                    f'Note: An identical file ({existing.original_filename}, Batch #{existing.pk}) was previously imported. '
                    'Row-level duplicate protection will safely skip already-imported rows.',
                )

            return redirect('imports:map_columns', pk=batch.pk)
    else:
        form = ExcelUploadForm()

    recent_batches = ImportBatch.objects.all()[:10]
    return render(request, 'imports/upload.html', {'form': form, 'recent_batches': recent_batches})


@role_required(User.Role.ADMIN, User.Role.MANAGER, User.Role.OPERATOR)
def map_columns_view(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    field_defs = (
        SALES_MAPPING_FIELDS
        if batch.file_type == ImportBatch.FileType.USDT_SALES
        else PAYMENTS_MAPPING_FIELDS
    )

    if request.method == 'POST':
        if 'change_sheet' in request.POST:
            new_sheet = request.POST.get('sheet_name', '').strip()
            inspected = inspect_excel_file(batch.original_file.path, sheet_name=new_sheet)
            batch.sheet_name = inspected['selected_sheet']
            batch.headers_json = inspected['headers']
            batch.preview_json = inspected['preview']
            batch.total_rows = inspected['total_rows']
            batch.column_mapping_json = suggest_column_mapping(
                inspected['headers'], batch.file_type, preview_rows=inspected['preview']
            )
            batch.save()
            return redirect('imports:map_columns', pk=batch.pk)

        mapping = {}
        for key, _, _ in field_defs:
            mapping[key] = request.POST.get(f'map_{key}', '').strip()

        run_matcher = request.POST.get('run_matcher', 'on') == 'on'
        execute_import_batch(batch, mapping=mapping, actor=request.user, run_matcher=run_matcher)
        messages.success(
            request,
            f'Import finished: {batch.imported_count} imported, {batch.duplicate_count} duplicates skipped, '
            f'{batch.flagged_count} flagged, {batch.rejected_count} rejected.',
        )
        return redirect('imports:batch_detail', pk=batch.pk)

    return render(
        request,
        'imports/map_columns.html',
        {
            'batch': batch,
            'field_defs': field_defs,
            'current_mapping': batch.column_mapping_json or {},
        },
    )


@login_required
def batch_detail_view(request, pk):
    from apps.clients.models import Client
    from apps.reconciliation.models import TransactionMatch

    batch = get_object_or_404(ImportBatch.objects.select_related('uploaded_by'), pk=pk)
    if batch.file_type == ImportBatch.FileType.USDT_SALES:
        matches = (
            TransactionMatch.objects.filter(sale__import_batch=batch)
            .select_related('sale', 'sale__client', 'payment', 'payment__client')
            .order_by('-is_confirmed', '-created_at')[:100]
        )
        imported_records = batch.imported_sales.select_related('client').order_by('source_row_number')[:100]
        clients = Client.objects.filter(sales__import_batch=batch).distinct().order_by('name')
    else:
        matches = (
            TransactionMatch.objects.filter(payment__import_batch=batch)
            .select_related('sale', 'sale__client', 'payment', 'payment__client')
            .order_by('-is_confirmed', '-created_at')[:100]
        )
        imported_records = batch.imported_payments.select_related('client').order_by('source_row_number')[:100]
        clients = Client.objects.filter(payments__import_batch=batch).distinct().order_by('name')

    return render(
        request,
        'imports/batch_detail.html',
        {
            'batch': batch,
            'matches': matches,
            'imported_records': imported_records,
            'batch_clients': clients,
        },
    )


@role_required(User.Role.ADMIN)
def reset_all_data_view(request):
    from django.views.decorators.http import require_POST
    from django.conf import settings
    from django.db import connection, transaction
    import shutil
    from pathlib import Path
    from apps.audit.models import AuditLog
    from apps.audit.services import log_audit_event
    from apps.clients.models import Client
    from apps.payments.models import PaymentRecord
    from apps.reconciliation.models import MatchDecisionHistory, TransactionMatch
    from apps.sales.models import UsdtSale

    if request.method != 'POST':
        from django.http import HttpResponseNotAllowed
        return HttpResponseNotAllowed(['POST'])

    file_paths = []
    for b in ImportBatch.objects.all():
        if b.original_file:
            try:
                file_paths.append(Path(b.original_file.path))
            except Exception:
                pass

    with transaction.atomic():
        MatchDecisionHistory.objects.all().delete()
        TransactionMatch.objects.all().delete()
        UsdtSale.objects.all().delete()
        PaymentRecord.objects.all().delete()
        ImportBatch.objects.all().delete()
        Client.objects.all().delete()
        AuditLog.objects.all().delete()

    # Delete uploaded files from MEDIA_ROOT/uploads
    for fpath in file_paths:
        if fpath.exists():
            try:
                fpath.unlink()
            except OSError:
                pass

    uploads_dir = Path(settings.MEDIA_ROOT) / 'uploads'
    if uploads_dir.exists():
        shutil.rmtree(uploads_dir, ignore_errors=True)

    # Reset SQLite autoincrement sequences cleanly
    if connection.vendor == 'sqlite':
        with connection.cursor() as cursor:
            for tbl in (
                'reconciliation_matchdecisionhistory',
                'reconciliation_transactionmatch',
                'sales_usdtsale',
                'payments_paymentrecord',
                'imports_importbatch',
                'clients_client',
                'audit_auditlog',
            ):
                cursor.execute('DELETE FROM sqlite_sequence WHERE name = %s', [tbl])

    log_audit_event(
        request,
        action='DELETE',
        entity_type='System',
        entity_id='reset_all_data',
        summary=f'Admin {request.user.username} reset all CRM data and deleted uploaded files',
    )
    messages.success(request, 'All CRM data and uploaded Excel files have been deleted.')
    return redirect('imports:upload')
