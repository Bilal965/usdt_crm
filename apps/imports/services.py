import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import pandas as pd
from django.db import transaction
from django.utils import timezone
from apps.audit.services import log_audit_event
from apps.clients.models import Client
from apps.payments.models import PaymentRecord, normalize_fintech_company
from apps.reconciliation.engine import run_matching_engine
from apps.sales.models import UsdtSale
from .models import ImportBatch

SALES_MAPPING_FIELDS = [
    ('client_name', 'Client Name', True),
    ('client_identifier', 'Client ID / Code', False),
    ('transaction_date', 'Transaction Date', True),
    ('usdt_quantity', 'CRYPPY Quantity Sold', True),
    ('selling_rate', 'CRYPPY Selling Rate', False),
    ('total_amount', 'Total Sale Amount', False),
    ('reference_number', 'Transaction Reference Number (Optional)', False),
    ('fintech_company', 'Fintech Company (if listed)', False),
    ('payment_status', 'Payment Status (if listed)', False),
    ('remarks', 'Remarks / Notes', False),
]

PAYMENTS_MAPPING_FIELDS = [
    ('client_name', 'Client / Payer Name', False),
    ('payment_datetime', 'Payment Date & Time', True),
    ('fintech_company', 'Fintech Company (auto-detected from Client if Airtel/Finopay/NSDL/Spice)', False),
    ('reference_number', 'Transaction Reference / UTR (Optional)', False),
    ('payment_amount', 'Payment Amount', True),
    ('fallback_payment_amount', 'Secondary Payment Amount (used if Primary is 0/blank)', False),
    ('payment_status', 'Payment Status (if listed)', False),
    ('bank_details', 'Bank / Transaction Details', False),
    ('remarks', 'Remarks / Notes', False),
]

HEADER_HINTS = {
    'client_name': ['client', 'customer', 'buyer', 'party', 'payer', 'sender', 'name'],
    'client_identifier': ['client id', 'customer id', 'code', 'identifier', 'account id'],
    'transaction_date': ['sale date', 'transaction date', 'trade date', 'date', 'dt'],
    'payment_datetime': ['payment date', 'credit date', 'txn date', 'date', 'timestamp', 'datetime'],
    'usdt_quantity': ['cryppy', 'cryppy sold', 'cryppy amount', 'usdt', 'qty', 'quantity', 'usdt sold', 'usdt amount', 'crypto'],
    'selling_rate': ['rate', 'selling rate', 'price', 'unit price'],
    'total_amount': ['total amount', 'total', 'sale amount', 'value', 'inr', 'fiat', 'amount'],
    'payment_amount': ['payment amount', 'amount received', 'received', 'credit', 'amount', 'paid'],
    'fintech_company': ['fintech', 'company', 'channel', 'provider', 'bank', 'platform', 'mode'],
    'reference_number': ['reference', 'ref', 'utr', 'rrn', 'txn id', 'transaction id', 'order id'],
    'payment_status': ['status', 'payment status', 'state'],
    'bank_details': ['particular', 'particulars', 'bank', 'account', 'ifsc', 'details', 'narration', 'description'],
    'remarks': ['remarks', 'remark', 'notes', 'note', 'comment'],
}


def compute_file_sha256(uploaded_file) -> str:
    hasher = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        hasher.update(chunk)
    uploaded_file.seek(0)
    return hasher.hexdigest()


def _clean_cell(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ''
    if pd.isna(val):
        return ''
    if isinstance(val, datetime):
        return val.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(val, date):
        return val.strftime('%Y-%m-%d')
    return str(val).strip()


def inspect_excel_file(file_path: str, sheet_name: str = None):
    """Read actual sheet names, headers, and preview rows without modifying source data."""
    with pd.ExcelFile(file_path, engine='openpyxl') as excel:
        sheets = excel.sheet_names
        selected_sheet = sheet_name if sheet_name in sheets else sheets[0]
        df = pd.read_excel(excel, sheet_name=selected_sheet, dtype=object)
    # Preserve actual column headers as strings
    headers = [str(col).strip() if str(col).strip() else f'Column_{idx + 1}' for idx, col in enumerate(df.columns)]
    df.columns = headers

    # Drop completely empty trailing/blank rows while tracking original Excel row numbers (1-indexed header + row)
    rows = []
    for idx, series in df.iterrows():
        row_dict = {h: _clean_cell(series[h]) for h in headers}
        if any(v != '' for v in row_dict.values()):
            rows.append({'excel_row_number': int(idx) + 2, 'data': row_dict})

    return {
        'sheets': sheets,
        'selected_sheet': selected_sheet,
        'headers': headers,
        'total_rows': len(rows),
        'preview': rows[:15],
        'all_rows': rows,
    }


def suggest_column_mapping(headers: list, file_type: str, preview_rows: list = None) -> dict:
    """Suggest column mappings from actual headers without assuming missing columns."""
    field_defs = SALES_MAPPING_FIELDS if file_type == ImportBatch.FileType.USDT_SALES else PAYMENTS_MAPPING_FIELDS
    used = set()
    mapping = {}
    scored = []

    for key, _, _ in field_defs:
        hints = HEADER_HINTS.get(key, [])
        for h in headers:
            norm = re.sub(r'[^a-z0-9]+', ' ', h.lower()).strip()
            score = 0
            for hint in hints:
                if norm == hint:
                    score = max(score, 100 + len(hint))
                elif hint in norm:
                    score = max(score, 60 + len(hint))
            if key in ('total_amount', 'payment_amount') and ('usdt' in norm or 'cryppy' in norm):
                score = 0
            if key == 'usdt_quantity' and ('inr' in norm or 'fiat' in norm):
                score = 0
            if score > 0:
                scored.append((score, key, h))

    scored.sort(reverse=True, key=lambda x: x[0])
    for _, key, h in scored:
        if key not in mapping and h not in used:
            mapping[key] = h
            used.add(h)

    # Sample-value fallback for unnamed/cryptic date columns (e.g., header "c")
    date_field = 'transaction_date' if file_type == ImportBatch.FileType.USDT_SALES else 'payment_datetime'
    if not mapping.get(date_field) and preview_rows:
        for h in headers:
            if h in used:
                continue
            vals = [str(r.get('data', {}).get(h, '')).strip() for r in preview_rows]
            non_empty = [v for v in vals if v]
            if len(non_empty) >= 2:
                parsed_ok = sum(1 for v in non_empty if not re.match(r'^\d+(\.\d+)?$', v) and _parse_date(v)[1])
                if parsed_ok / len(non_empty) >= 0.7:
                    mapping[date_field] = h
                    used.add(h)
                    break

    # Fallback amount columns (e.g. "TOTAL AMT USDT" or "Amount Paid2")
    if file_type == ImportBatch.FileType.USDT_SALES and not mapping.get('total_amount'):
        for h in headers:
            if h not in used and 'total' in h.lower():
                mapping['total_amount'] = h
                used.add(h)
                break
    elif file_type == ImportBatch.FileType.PAYMENTS_RECEIVED and not mapping.get('fallback_payment_amount'):
        for h in headers:
            if h not in used and any(tok in h.lower() for tok in ('total amt', 'amount paid2', 'amount paid 2')):
                mapping['fallback_payment_amount'] = h
                used.add(h)
                break

    for key, _, _ in field_defs:
        mapping.setdefault(key, '')
    return mapping


def _parse_decimal(raw: str):
    txt = (raw or '').strip()
    if not txt:
        return None, False
    cleaned = re.sub(r'[,₹$€£\s]', '', txt)
    cleaned = re.sub(r'^(CRYPPY|usdt|inr|rs\.?)', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'(CRYPPY|usdt|inr|rs\.?)$', '', cleaned, flags=re.IGNORECASE)
    try:
        val = Decimal(cleaned)
        return val, True
    except (InvalidOperation, ValueError):
        return None, False


def _parse_date(raw: str):
    txt = (raw or '').strip()
    if not txt:
        return None, False
    ts = pd.to_datetime(txt, errors='coerce', dayfirst=True)
    if pd.isna(ts):
        return None, False
    return ts.date(), True


def _parse_datetime(raw: str):
    txt = (raw or '').strip()
    if not txt:
        return None, False
    ts = pd.to_datetime(txt, errors='coerce', dayfirst=True)
    if pd.isna(ts):
        return None, False
    dt = ts.to_pydatetime()
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt, True


def _row_hash(file_type: str, row_dict: dict) -> str:
    canonical = json.dumps({'type': file_type, 'row': row_dict}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _resolve_or_create_client(client_name: str, client_identifier: str = ''):
    name = (client_name or '').strip()
    if not name:
        return None
    client = Client.objects.filter(name__iexact=name).first()
    if client:
        if client_identifier and not client.client_code:
            client.client_code = client_identifier
            client.save(update_fields=['client_code', 'updated_at'])
        return client
    return Client.objects.create(name=name, client_code=client_identifier)


def execute_import_batch(batch: ImportBatch, mapping: dict, actor, run_matcher: bool = True) -> ImportBatch:
    """Validate, detect duplicates, import intact rows into DB, and run matching engine."""
    inspected = inspect_excel_file(batch.original_file.path, sheet_name=batch.sheet_name or None)
    all_rows = inspected['all_rows']

    imported_count = 0
    duplicate_count = 0
    flagged_count = 0
    rejected_count = 0
    error_report = []

    def get_mapped(row_data: dict, field_key: str) -> str:
        col = mapping.get(field_key, '')
        return row_data.get(col, '').strip() if col else ''

    with transaction.atomic():
        if batch.file_type == ImportBatch.FileType.USDT_SALES:
            existing_hashes = set(UsdtSale.objects.values_list('row_hash', flat=True))
        else:
            existing_hashes = set(PaymentRecord.objects.values_list('row_hash', flat=True))

        client_cache = {c.name.strip().lower(): c for c in Client.objects.all()}

        def get_or_create_client_cached(c_name: str, c_id: str = ''):
            name = (c_name or '').strip()
            if not name:
                return None
            key = name.lower()
            c_obj = client_cache.get(key)
            if c_obj is not None:
                if c_id and not c_obj.client_code:
                    c_obj.client_code = c_id
                    c_obj.save(update_fields=['client_code', 'updated_at'])
                return c_obj
            c_obj = Client.objects.create(name=name, client_code=c_id)
            client_cache[key] = c_obj
            return c_obj

        batch_seen_counts = {}

        for item in all_rows:
            excel_row_num = item['excel_row_number']
            raw_data = item['data']
            base_hash = _row_hash(batch.file_type, raw_data)
            occ = batch_seen_counts.get(base_hash, 0) + 1
            batch_seen_counts[base_hash] = occ
            rhash = hashlib.sha256(f'{base_hash}:{occ}'.encode('utf-8')).hexdigest()

            if rhash in existing_hashes or (occ == 1 and base_hash in existing_hashes):
                duplicate_count += 1
                continue
            existing_hashes.add(rhash)

            if batch.file_type == ImportBatch.FileType.USDT_SALES:
                flags = []
                client_raw = get_mapped(raw_data, 'client_name')
                client_id_raw = get_mapped(raw_data, 'client_identifier')
                date_raw = get_mapped(raw_data, 'transaction_date')
                qty_raw = get_mapped(raw_data, 'usdt_quantity')
                rate_raw = get_mapped(raw_data, 'selling_rate')
                total_raw = get_mapped(raw_data, 'total_amount')
                ref_raw = get_mapped(raw_data, 'reference_number')
                fintech_raw = get_mapped(raw_data, 'fintech_company')
                remarks_raw = get_mapped(raw_data, 'remarks')

                tx_date, date_ok = _parse_date(date_raw)
                qty, qty_ok = _parse_decimal(qty_raw)
                rate, rate_ok = _parse_decimal(rate_raw)
                total_amt, total_ok = _parse_decimal(total_raw)

                if not client_raw:
                    flags.append('Missing Client Name')
                if not date_raw:
                    flags.append('Missing Transaction Date')
                elif not date_ok:
                    flags.append(f'Invalid Date ({date_raw})')
                if not qty_raw:
                    flags.append('Missing CRYPPY Quantity')
                elif not qty_ok or qty <= Decimal('0'):
                    rejected_count += 1
                    error_report.append({
                        'row': excel_row_num,
                        'reason': f'Invalid CRYPPY quantity "{qty_raw}"',
                        'raw_data': raw_data,
                    })
                    continue
                if rate_raw and not rate_ok:
                    flags.append(f'Invalid Selling Rate ({rate_raw})')
                if total_raw and not total_ok:
                    flags.append(f'Invalid Total Amount ({total_raw})')
                if not ref_raw:
                    flags.append('Missing Reference Number')

                # Never invent missing total_amount unless both qty and rate are present in the file
                if total_amt is None and qty is not None and rate is not None:
                    total_amt = (qty * rate).quantize(Decimal('0.01'))

                client_obj = get_or_create_client_cached(client_raw, client_id_raw)
                sale_fintech = fintech_raw
                if not sale_fintech and client_raw:
                    inferred_s_ft = normalize_fintech_company(client_raw)
                    if inferred_s_ft in (
                        PaymentRecord.FintechCompany.AIRTEL,
                        PaymentRecord.FintechCompany.FINOPAY,
                        PaymentRecord.FintechCompany.NSDL,
                        PaymentRecord.FintechCompany.SPICE_MONEY,
                    ):
                        sale_fintech = inferred_s_ft
                is_flagged = len(flags) > 0
                if is_flagged:
                    flagged_count += 1

                UsdtSale.objects.create(
                    client=client_obj,
                    client_name_raw=client_raw,
                    client_identifier=client_id_raw,
                    transaction_date=tx_date,
                    usdt_quantity=qty,
                    selling_rate=rate,
                    total_amount=total_amt,
                    reference_number=ref_raw,
                    fintech_company=sale_fintech,
                    remarks=remarks_raw,
                    original_row_data=raw_data,
                    source_filename=batch.original_filename,
                    source_row_number=excel_row_num,
                    import_batch=batch,
                    row_hash=rhash,
                    validation_flags=flags,
                    is_flagged=is_flagged,
                    created_by=actor,
                )
                imported_count += 1

            else:
                flags = []
                client_raw = get_mapped(raw_data, 'client_name')
                dt_raw = get_mapped(raw_data, 'payment_datetime')
                fintech_raw = get_mapped(raw_data, 'fintech_company')
                ref_raw = get_mapped(raw_data, 'reference_number')
                amt_raw = get_mapped(raw_data, 'payment_amount')
                status_raw = get_mapped(raw_data, 'payment_status')
                bank_raw = get_mapped(raw_data, 'bank_details')
                remarks_raw = get_mapped(raw_data, 'remarks')

                pay_dt, dt_ok = _parse_datetime(dt_raw)
                pay_amt, amt_ok = _parse_decimal(amt_raw)
                fallback_raw = get_mapped(raw_data, 'fallback_payment_amount')
                if (not amt_ok or pay_amt is None or pay_amt <= Decimal('0')) and fallback_raw:
                    fb_amt, fb_ok = _parse_decimal(fallback_raw)
                    if fb_ok and fb_amt is not None and abs(fb_amt) > Decimal('0'):
                        pay_amt = abs(fb_amt).quantize(Decimal('0.01'))
                        amt_ok = True
                        amt_raw = fallback_raw
                        flags.append(f'Used secondary payment column ({fallback_raw})')

                fintech_norm = normalize_fintech_company(fintech_raw)
                if not fintech_raw and client_raw:
                    inferred = normalize_fintech_company(client_raw)
                    if inferred in (
                        PaymentRecord.FintechCompany.AIRTEL,
                        PaymentRecord.FintechCompany.FINOPAY,
                        PaymentRecord.FintechCompany.NSDL,
                        PaymentRecord.FintechCompany.SPICE_MONEY,
                    ):
                        fintech_norm = inferred

                if not dt_raw:
                    flags.append('Missing Payment Date')
                elif not dt_ok:
                    flags.append(f'Invalid Payment Date ({dt_raw})')
                if not fintech_raw and fintech_norm == PaymentRecord.FintechCompany.UNSPECIFIED:
                    flags.append('Missing Fintech Company')
                elif fintech_norm == PaymentRecord.FintechCompany.OTHER:
                    flags.append(f'Unrecognized Fintech ({fintech_raw})')
                if not ref_raw:
                    flags.append('Missing Transaction Reference')
                if not amt_raw:
                    flags.append('Missing Payment Amount')
                elif not amt_ok or pay_amt <= Decimal('0'):
                    rejected_count += 1
                    error_report.append({
                        'row': excel_row_num,
                        'reason': f'Invalid payment amount "{amt_raw}"',
                        'raw_data': raw_data,
                    })
                    continue

                pay_status = PaymentRecord.PaymentStatus.RECEIVED
                if status_raw:
                    low_st = status_raw.lower()
                    if 'fail' in low_st:
                        pay_status = PaymentRecord.PaymentStatus.FAILED
                    elif 'pend' in low_st:
                        pay_status = PaymentRecord.PaymentStatus.PENDING
                    elif 'revers' in low_st:
                        pay_status = PaymentRecord.PaymentStatus.REVERSED

                client_obj = get_or_create_client_cached(client_raw)
                is_flagged = len(flags) > 0
                if is_flagged:
                    flagged_count += 1

                PaymentRecord.objects.create(
                    client=client_obj,
                    client_name_raw=client_raw,
                    payment_datetime=pay_dt,
                    fintech_company=fintech_norm,
                    fintech_raw=fintech_raw,
                    reference_number=ref_raw,
                    payment_amount=pay_amt,
                    payment_status=pay_status,
                    bank_details=bank_raw,
                    remarks=remarks_raw,
                    original_row_data=raw_data,
                    source_filename=batch.original_filename,
                    source_row_number=excel_row_num,
                    import_batch=batch,
                    row_hash=rhash,
                    validation_flags=flags,
                    is_flagged=is_flagged,
                    created_by=actor,
                )
                imported_count += 1

    match_summary = {}
    if run_matcher and imported_count > 0:
        match_summary = run_matching_engine(actor=actor)

    batch.column_mapping_json = mapping
    batch.total_rows = len(all_rows)
    batch.imported_count = imported_count
    batch.duplicate_count = duplicate_count
    batch.flagged_count = flagged_count
    batch.rejected_count = rejected_count
    batch.error_report_json = error_report
    batch.matching_summary_json = match_summary
    batch.status = (
        ImportBatch.Status.COMPLETED_WITH_ERRORS
        if (rejected_count > 0 or flagged_count > 0)
        else ImportBatch.Status.COMPLETED
    )
    batch.completed_at = timezone.now()
    batch.save()

    log_audit_event(
        actor,
        action='IMPORT',
        entity_type='ImportBatch',
        entity_id=batch.pk,
        summary=(
            f'Imported {batch.original_filename} ({batch.get_file_type_display()}): '
            f'{imported_count} imported, {duplicate_count} duplicates skipped, '
            f'{flagged_count} flagged, {rejected_count} rejected'
        ),
        after_data={
            'imported_count': imported_count,
            'duplicate_count': duplicate_count,
            'flagged_count': flagged_count,
            'rejected_count': rejected_count,
            'matching_summary': match_summary,
        },
    )
    return batch
