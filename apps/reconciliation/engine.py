from decimal import Decimal
from django.db import transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from apps.audit.services import log_audit_event
from apps.payments.models import PaymentRecord, normalize_fintech_company
from apps.sales.models import UsdtSale
from .models import MatchDecisionHistory, TransactionMatch

AMOUNT_TOLERANCE_RATIO = Decimal('0.005')
AMOUNT_TOLERANCE_MIN = Decimal('1.00')


def _amount_tolerance(target: Decimal) -> Decimal:
    return max(AMOUNT_TOLERANCE_MIN, (target * AMOUNT_TOLERANCE_RATIO).quantize(Decimal('0.01')))


def _clients_match(sale: UsdtSale, payment: PaymentRecord) -> bool:
    if sale.client_id and payment.client_id:
        return sale.client_id == payment.client_id
    s_name = sale.display_client.strip().lower()
    p_name = payment.display_client.strip().lower()
    if s_name and p_name:
        return s_name == p_name
    s_id = (sale.client_identifier or '').strip().lower()
    if s_id and p_name:
        return s_id == p_name
    return False


def _clients_conflict(sale: UsdtSale, payment: PaymentRecord) -> bool:
    if sale.client_id and payment.client_id and sale.client_id != payment.client_id:
        return True
    s_name = sale.display_client.strip().lower()
    p_name = payment.display_client.strip().lower()
    if s_name and p_name and s_name != p_name:
        return True
    return False


def _references_conflict(sale: UsdtSale, payment: PaymentRecord) -> bool:
    return bool(
        sale.reference_normalized
        and payment.reference_normalized
        and sale.reference_normalized != payment.reference_normalized
    )


def _fintech_conflicts(sale: UsdtSale, payment: PaymentRecord) -> bool:
    if not sale.fintech_company or payment.fintech_company in (
        PaymentRecord.FintechCompany.UNSPECIFIED,
        PaymentRecord.FintechCompany.OTHER,
    ):
        return False
    sale_ft = normalize_fintech_company(sale.fintech_company)
    return sale_ft != PaymentRecord.FintechCompany.UNSPECIFIED and sale_ft != payment.fintech_company


def _refresh_single_payment_status(payment: PaymentRecord):
    if payment.matching_status == PaymentRecord.MatchingStatus.DUPLICATE:
        return
    p_confirmed = payment.matches.filter(is_confirmed=True)
    p_pending = payment.matches.filter(
        is_confirmed=False, match_status=TransactionMatch.MatchStatus.PENDING_VERIFICATION
    )
    if p_confirmed.exists():
        matched_amt = p_confirmed.aggregate(total=Coalesce(Sum('matched_amount'), Decimal('0.00')))['total']
        if payment.payment_amount is None or abs(matched_amt - payment.payment_amount) <= _amount_tolerance(payment.payment_amount):
            payment.matching_status = PaymentRecord.MatchingStatus.MATCHED
        elif matched_amt < payment.payment_amount:
            payment.matching_status = PaymentRecord.MatchingStatus.PARTIALLY_MATCHED
        else:
            payment.matching_status = PaymentRecord.MatchingStatus.OVERPAID
    elif p_pending.exists():
        payment.matching_status = PaymentRecord.MatchingStatus.PENDING_VERIFICATION
    else:
        payment.matching_status = PaymentRecord.MatchingStatus.UNMATCHED
    payment.save(update_fields=['matching_status', 'updated_at'])


def refresh_sale_and_payment_statuses(sale: UsdtSale, payment: PaymentRecord = None):
    """Recalculate sale and payment matching/payment statuses strictly from DB matches."""
    confirmed_qs = sale.matches.filter(is_confirmed=True)
    pending_qs = sale.matches.filter(
        is_confirmed=False, match_status=TransactionMatch.MatchStatus.PENDING_VERIFICATION
    )

    if sale.matching_status == UsdtSale.MatchingStatus.DUPLICATE:
        pass
    elif confirmed_qs.exists():
        total_matched = confirmed_qs.aggregate(total=Coalesce(Sum('matched_amount'), Decimal('0.00')))['total']
        if sale.total_amount is None:
            sale.matching_status = UsdtSale.MatchingStatus.MATCHED
            sale.payment_status = UsdtSale.PaymentStatus.PAID
        else:
            tol = _amount_tolerance(sale.total_amount)
            diff = total_matched - sale.total_amount
            if abs(diff) <= tol:
                sale.matching_status = UsdtSale.MatchingStatus.MATCHED
                sale.payment_status = UsdtSale.PaymentStatus.PAID
            elif diff < -tol:
                sale.matching_status = UsdtSale.MatchingStatus.PARTIALLY_MATCHED
                sale.payment_status = UsdtSale.PaymentStatus.PARTIAL
            else:
                sale.matching_status = UsdtSale.MatchingStatus.OVERPAID
                sale.payment_status = UsdtSale.PaymentStatus.OVERPAID
    elif pending_qs.exists():
        sale.matching_status = UsdtSale.MatchingStatus.PENDING_VERIFICATION
        sale.payment_status = UsdtSale.PaymentStatus.PENDING_VERIFICATION
    else:
        sale.matching_status = UsdtSale.MatchingStatus.UNMATCHED
        sale.payment_status = UsdtSale.PaymentStatus.UNPAID

    sale.save(update_fields=['matching_status', 'payment_status', 'updated_at'])

    if payment is not None:
        _refresh_single_payment_status(payment)


def score_candidate_pair(sale: UsdtSale, payment: PaymentRecord, sale_remaining=None):
    """Evaluate how strongly a sale and payment match across 5 criteria."""
    score = Decimal('0')
    criteria = []
    exact_ref = False
    has_conflict = False

    # 1. Transaction Reference Number
    if sale.reference_normalized and payment.reference_normalized:
        if sale.reference_normalized == payment.reference_normalized:
            score += Decimal('50')
            criteria.append('Exact Reference Match')
            exact_ref = True
        elif len(sale.reference_normalized) >= 5 and len(payment.reference_normalized) >= 5 and (
            sale.reference_normalized in payment.reference_normalized
            or payment.reference_normalized in sale.reference_normalized
        ):
            score += Decimal('25')
            criteria.append('Partial Reference Overlap')
        else:
            has_conflict = True
            criteria.append('Reference Mismatch')

    # 2. Client Name / Identifier
    if _clients_match(sale, payment):
        score += Decimal('25')
        criteria.append('Client Match')
    elif _clients_conflict(sale, payment):
        score -= Decimal('15')
        criteria.append('Client Mismatch')
        has_conflict = True

    # 3. Payment Amount vs Remaining Sale Amount
    if sale_remaining is not None:
        remaining = sale_remaining
    else:
        remaining = sale.pending_amount if sale.total_amount is not None else None

    if remaining is not None and payment.payment_amount is not None:
        tol = _amount_tolerance(remaining if remaining > 0 else payment.payment_amount)
        diff = payment.payment_amount - remaining
        if abs(diff) <= tol:
            score += Decimal('20')
            criteria.append('Exact Amount Match')
        elif Decimal('0') < payment.payment_amount < remaining:
            score += Decimal('12')
            criteria.append('Partial Amount')
        elif diff > tol:
            score += Decimal('8')
            criteria.append('Split / Multi-Sale Amount')

    # 4. Transaction Date Proximity
    if sale.transaction_date and payment.payment_datetime:
        p_date = payment.payment_datetime.date()
        days_diff = abs((p_date - sale.transaction_date).days)
        if days_diff == 0:
            score += Decimal('10')
            criteria.append('Same Date')
        elif days_diff <= 2:
            score += Decimal('7')
            criteria.append(f'Date within {days_diff}d')
        elif days_diff <= 5:
            score += Decimal('3')
            criteria.append(f'Date within {days_diff}d')

    # 5. Fintech Company (when sale specifies one)
    if sale.fintech_company and payment.fintech_company not in (
        PaymentRecord.FintechCompany.UNSPECIFIED,
        PaymentRecord.FintechCompany.OTHER,
    ):
        sale_ft = normalize_fintech_company(sale.fintech_company)
        if sale_ft == payment.fintech_company:
            score += Decimal('10')
            criteria.append(f'Fintech Match ({payment.get_fintech_company_display()})')
        elif sale_ft != PaymentRecord.FintechCompany.UNSPECIFIED:
            score -= Decimal('15')
            criteria.append('Fintech Mismatch')
            has_conflict = True

    return score, criteria, exact_ref, has_conflict


def detect_potential_duplicates():
    """Flag duplicate reference+amount combinations without deleting any original data."""
    seen_sales = {}
    for sale in UsdtSale.objects.order_by('id'):
        if sale.reference_normalized and sale.total_amount is not None:
            key = (sale.reference_normalized, str(sale.total_amount), str(sale.transaction_date or ''))
            if key in seen_sales:
                if sale.matching_status != UsdtSale.MatchingStatus.DUPLICATE:
                    sale.matching_status = UsdtSale.MatchingStatus.DUPLICATE
                    sale.is_flagged = True
                    if 'Potential duplicate sale reference & amount' not in sale.validation_flags:
                        sale.validation_flags = [*sale.validation_flags, 'Potential duplicate sale reference & amount']
                    sale.save(update_fields=['matching_status', 'is_flagged', 'validation_flags', 'updated_at'])
            else:
                seen_sales[key] = sale.id

    seen_payments = {}
    for pay in PaymentRecord.objects.order_by('id'):
        if pay.reference_normalized and pay.payment_amount is not None:
            key = (pay.reference_normalized, pay.fintech_company, str(pay.payment_amount))
            if key in seen_payments:
                if pay.matching_status != PaymentRecord.MatchingStatus.DUPLICATE:
                    pay.matching_status = PaymentRecord.MatchingStatus.DUPLICATE
                    pay.is_flagged = True
                    if 'Potential duplicate payment reference & amount' not in pay.validation_flags:
                        pay.validation_flags = [*pay.validation_flags, 'Potential duplicate payment reference & amount']
                    pay.save(update_fields=['matching_status', 'is_flagged', 'validation_flags', 'updated_at'])
            else:
                seen_payments[key] = pay.id


def _create_confirmed_match(
    sale: UsdtSale,
    payment: PaymentRecord,
    alloc_amount: Decimal,
    sale_paid: Decimal,
    m_type: str,
    criteria: list,
    notes: str,
    actor,
):
    if sale.total_amount is None or payment.payment_amount is None:
        m_status = TransactionMatch.MatchStatus.MATCHED
    else:
        tol = _amount_tolerance(sale.total_amount)
        projected = sale_paid + alloc_amount
        if abs(projected - sale.total_amount) <= tol:
            m_status = TransactionMatch.MatchStatus.MATCHED
        elif projected < sale.total_amount - tol:
            m_status = TransactionMatch.MatchStatus.PARTIALLY_MATCHED
        else:
            m_status = TransactionMatch.MatchStatus.OVERPAID

    match = TransactionMatch.objects.create(
        sale=sale,
        payment=payment,
        matched_amount=alloc_amount,
        match_type=m_type,
        match_status=m_status,
        confidence_score=Decimal('95.00') if m_type == TransactionMatch.MatchType.AUTO_EXACT else Decimal('85.00'),
        criteria_matched=criteria,
        is_confirmed=True,
        confirmed_by=actor if getattr(actor, 'is_authenticated', False) else None,
        confirmed_at=timezone.now(),
        notes=notes,
    )
    MatchDecisionHistory.objects.create(
        sale=sale,
        payment=payment,
        match=match,
        action=MatchDecisionHistory.Action.AUTO_MATCH,
        previous_status=sale.matching_status,
        new_status=m_status,
        notes=', '.join(criteria),
        actor=actor if getattr(actor, 'is_authenticated', False) else None,
    )
    return match


@transaction.atomic
def run_matching_engine(actor=None):
    """
    Multi-pass matching with Smart Split / FIFO Payment Allocation:
      Pass 1: Exact normalized Reference Number (capped to min(sale_remaining, payment_unallocated))
      Pass 2: Same-client exact single-amount match (when references don't conflict)
      Pass 3: Same-client FIFO chronological split allocation across open sales
              (leftover payment stays as unallocated advance credit for future sales)
      Pass 4: Uncertain / cross-client candidate pairs sent to Pending Verification
    """
    detect_potential_duplicates()

    candidate_sales = list(
        UsdtSale.objects.select_related('client')
        .exclude(matching_status=UsdtSale.MatchingStatus.DUPLICATE)
        .filter(
            matching_status__in=[
                UsdtSale.MatchingStatus.UNMATCHED,
                UsdtSale.MatchingStatus.PARTIALLY_MATCHED,
                UsdtSale.MatchingStatus.UNDERPAID,
                UsdtSale.MatchingStatus.PENDING_VERIFICATION,
            ]
        )
        .annotate(
            confirmed_paid_agg=Coalesce(
                Sum('matches__matched_amount', filter=Q(matches__is_confirmed=True)),
                Decimal('0.00'),
            )
        )
        .order_by('transaction_date', 'id')
    )
    candidate_payments = list(
        PaymentRecord.objects.select_related('client')
        .exclude(matching_status=PaymentRecord.MatchingStatus.DUPLICATE)
        .filter(
            matching_status__in=[
                PaymentRecord.MatchingStatus.UNMATCHED,
                PaymentRecord.MatchingStatus.PARTIALLY_MATCHED,
                PaymentRecord.MatchingStatus.PENDING_VERIFICATION,
            ]
        )
        .exclude(payment_status__in=[PaymentRecord.PaymentStatus.FAILED, PaymentRecord.PaymentStatus.REVERSED])
        .annotate(
            confirmed_matched_agg=Coalesce(
                Sum('matches__matched_amount', filter=Q(matches__is_confirmed=True)),
                Decimal('0.00'),
            )
        )
        .order_by('payment_datetime', 'id')
    )

    existing_pairs = set(TransactionMatch.objects.values_list('sale_id', 'payment_id'))
    sale_paid_map = {s.id: s.confirmed_paid_agg for s in candidate_sales}
    payment_unalloc_map = {
        p.id: (
            max(Decimal('0.00'), p.payment_amount - p.confirmed_matched_agg)
            if p.payment_amount is not None
            else Decimal('0.00')
        )
        for p in candidate_payments
    }

    ref_sale_counts = {}
    for s in candidate_sales:
        if s.reference_normalized:
            ref_sale_counts[s.reference_normalized] = ref_sale_counts.get(s.reference_normalized, 0) + 1

    ref_pay_counts = {}
    for p in candidate_payments:
        if p.reference_normalized:
            ref_pay_counts[p.reference_normalized] = ref_pay_counts.get(p.reference_normalized, 0) + 1

    auto_confirmed = 0
    sent_to_review = 0
    touched_sales = {}
    touched_payments = {}

    def sale_remaining(s: UsdtSale):
        if s.total_amount is None:
            return None
        return max(Decimal('0.00'), s.total_amount - sale_paid_map.get(s.id, Decimal('0.00')))

    # Clean stale unconfirmed suggestions before re-evaluating
    # (Preserves confirmed matches; avoids duplicate obsolete suggestions)
    # Only evaluate pairs not yet in existing_pairs.

    # ---- PASS 1: Unique Exact Transaction Reference ----
    for sale in candidate_sales:
        s_rem = sale_remaining(sale)
        if s_rem is not None and s_rem <= Decimal('0'):
            continue
        if not sale.reference_normalized or ref_sale_counts.get(sale.reference_normalized, 0) != 1:
            continue

        for payment in candidate_payments:
            if (sale.id, payment.id) in existing_pairs:
                continue
            unalloc = payment_unalloc_map.get(payment.id, Decimal('0.00'))
            if unalloc <= Decimal('0') and payment.payment_amount is not None:
                continue
            if not payment.reference_normalized or ref_pay_counts.get(payment.reference_normalized, 0) != 1:
                continue
            if sale.reference_normalized != payment.reference_normalized:
                continue
            if _clients_conflict(sale, payment) or _fintech_conflicts(sale, payment):
                continue

            alloc = min(s_rem, unalloc) if (s_rem is not None and payment.payment_amount is not None) else unalloc
            if alloc <= Decimal('0') and payment.payment_amount is not None:
                continue

            m_type = (
                TransactionMatch.MatchType.AUTO_EXACT
                if (s_rem is None or alloc >= s_rem - _amount_tolerance(sale.total_amount))
                else TransactionMatch.MatchType.AUTO_PARTIAL
            )
            _create_confirmed_match(
                sale=sale,
                payment=payment,
                alloc_amount=alloc,
                sale_paid=sale_paid_map.get(sale.id, Decimal('0.00')),
                m_type=m_type,
                criteria=['Exact Reference Match'],
                notes='Auto-matched via exact transaction reference.',
                actor=actor,
            )
            existing_pairs.add((sale.id, payment.id))
            sale_paid_map[sale.id] = sale_paid_map.get(sale.id, Decimal('0.00')) + alloc
            if payment.payment_amount is not None:
                payment_unalloc_map[payment.id] = max(Decimal('0.00'), unalloc - alloc)
            touched_sales[sale.id] = sale
            touched_payments[payment.id] = payment
            auto_confirmed += 1
            s_rem = sale_remaining(sale)
            if s_rem is not None and s_rem <= Decimal('0'):
                break

    # ---- PASS 2: Same-Client Exact Single-Amount Match (no conflicting refs) ----
    for payment in candidate_payments:
        unalloc = payment_unalloc_map.get(payment.id, Decimal('0.00'))
        if unalloc <= Decimal('0') or payment.payment_amount is None:
            continue
        if not payment.display_client.strip():
            continue

        exact_amt_sales = []
        for sale in candidate_sales:
            if (sale.id, payment.id) in existing_pairs:
                continue
            s_rem = sale_remaining(sale)
            if s_rem is None or s_rem <= Decimal('0'):
                continue
            if not _clients_match(sale, payment):
                continue
            if _references_conflict(sale, payment) or _fintech_conflicts(sale, payment):
                continue
            if abs(unalloc - s_rem) <= _amount_tolerance(s_rem):
                exact_amt_sales.append((sale, s_rem))

        # Match chronologically to the earliest matching open sale
        if exact_amt_sales:
            sale, s_rem = exact_amt_sales[0]
            alloc = min(s_rem, unalloc)
            _create_confirmed_match(
                sale=sale,
                payment=payment,
                alloc_amount=alloc,
                sale_paid=sale_paid_map.get(sale.id, Decimal('0.00')),
                m_type=TransactionMatch.MatchType.AUTO_EXACT,
                criteria=['Client Match', 'Exact Amount Match'],
                notes='Auto-matched single payment to exact open sale balance.',
                actor=actor,
            )
            existing_pairs.add((sale.id, payment.id))
            sale_paid_map[sale.id] = sale_paid_map.get(sale.id, Decimal('0.00')) + alloc
            payment_unalloc_map[payment.id] = max(Decimal('0.00'), unalloc - alloc)
            touched_sales[sale.id] = sale
            touched_payments[payment.id] = payment
            auto_confirmed += 1

    # ---- PASS 3: Same-Client FIFO Smart Split Allocation ----
    for payment in candidate_payments:
        unalloc = payment_unalloc_map.get(payment.id, Decimal('0.00'))
        if unalloc <= Decimal('0') or payment.payment_amount is None:
            continue
        if not payment.display_client.strip():
            continue

        for sale in candidate_sales:
            if unalloc <= Decimal('0'):
                break
            if (sale.id, payment.id) in existing_pairs:
                continue
            s_rem = sale_remaining(sale)
            if s_rem is None or s_rem <= Decimal('0'):
                continue
            if not _clients_match(sale, payment):
                continue
            if _references_conflict(sale, payment) or _fintech_conflicts(sale, payment):
                continue

            alloc = min(s_rem, unalloc)
            if alloc <= Decimal('0'):
                continue

            is_full_for_sale = abs(alloc - s_rem) <= _amount_tolerance(s_rem)
            m_type = (
                TransactionMatch.MatchType.AUTO_EXACT
                if is_full_for_sale
                else TransactionMatch.MatchType.AUTO_PARTIAL
            )
            _create_confirmed_match(
                sale=sale,
                payment=payment,
                alloc_amount=alloc,
                sale_paid=sale_paid_map.get(sale.id, Decimal('0.00')),
                m_type=m_type,
                criteria=['Client Match', 'FIFO Split Allocation'],
                notes='Auto-allocated via FIFO (oldest open sale first).',
                actor=actor,
            )
            existing_pairs.add((sale.id, payment.id))
            sale_paid_map[sale.id] = sale_paid_map.get(sale.id, Decimal('0.00')) + alloc
            unalloc = max(Decimal('0.00'), unalloc - alloc)
            payment_unalloc_map[payment.id] = unalloc
            touched_sales[sale.id] = sale
            touched_payments[payment.id] = payment
            auto_confirmed += 1

    # ---- PASS 4: Uncertain / Conflicting Candidates -> Manual Review ----
    for sale in candidate_sales:
        s_rem = sale_remaining(sale)
        if s_rem is not None and s_rem <= Decimal('0'):
            continue

        suggested_for_sale = []
        for payment in candidate_payments:
            if (sale.id, payment.id) in existing_pairs:
                continue
            unalloc = payment_unalloc_map.get(payment.id, Decimal('0.00'))
            if unalloc <= Decimal('0') and payment.payment_amount is not None:
                continue

            score, criteria, _, _ = score_candidate_pair(sale, payment, sale_remaining=s_rem)
            if score < Decimal('45'):
                continue

            alloc = min(s_rem, unalloc) if (s_rem is not None and payment.payment_amount is not None) else unalloc
            if alloc <= Decimal('0') and payment.payment_amount is not None:
                continue

            suggested_for_sale.append((score, payment, alloc, criteria))

        if suggested_for_sale:
            suggested_for_sale.sort(key=lambda item: item[0], reverse=True)
            for score, payment, alloc, criteria in suggested_for_sale[:3]:
                match = TransactionMatch.objects.create(
                    sale=sale,
                    payment=payment,
                    matched_amount=alloc,
                    match_type=TransactionMatch.MatchType.SUGGESTED,
                    match_status=TransactionMatch.MatchStatus.PENDING_VERIFICATION,
                    confidence_score=score,
                    criteria_matched=criteria,
                    is_confirmed=False,
                    notes='Sent to manual review (uncertain or conflicting criteria).',
                )
                MatchDecisionHistory.objects.create(
                    sale=sale,
                    payment=payment,
                    match=match,
                    action=MatchDecisionHistory.Action.SUGGESTED,
                    previous_status=sale.matching_status,
                    new_status=TransactionMatch.MatchStatus.PENDING_VERIFICATION,
                    notes=', '.join(criteria),
                    actor=actor if getattr(actor, 'is_authenticated', False) else None,
                )
                existing_pairs.add((sale.id, payment.id))
                touched_sales[sale.id] = sale
                touched_payments[payment.id] = payment
                sent_to_review += 1

    for s in touched_sales.values():
        refresh_sale_and_payment_statuses(s, None)
    for p in touched_payments.values():
        _refresh_single_payment_status(p)

    return {'auto_confirmed': auto_confirmed, 'sent_to_review': sent_to_review}


@transaction.atomic
def reset_and_rebalance_fifo(actor=None):
    """Clear existing matches and re-run FIFO allocation cleanly across all sales & payments."""
    deleted_count, _ = TransactionMatch.objects.all().delete()

    UsdtSale.objects.exclude(matching_status=UsdtSale.MatchingStatus.DUPLICATE).update(
        matching_status=UsdtSale.MatchingStatus.UNMATCHED,
        payment_status=UsdtSale.PaymentStatus.UNPAID,
    )
    PaymentRecord.objects.exclude(matching_status=PaymentRecord.MatchingStatus.DUPLICATE).update(
        matching_status=PaymentRecord.MatchingStatus.UNMATCHED,
    )

    result = run_matching_engine(actor=actor)
    if actor and getattr(actor, 'is_authenticated', False):
        log_audit_event(
            actor,
            action='VERIFY',
            entity_type='Reconciliation',
            entity_id='fifo_rebalance',
            summary=(
                f'Reset {deleted_count} previous matches and ran FIFO rebalance: '
                f"{result['auto_confirmed']} auto-confirmed, {result['sent_to_review']} sent to review"
            ),
        )
    return result


@transaction.atomic
def confirm_match(match_id: int, actor, notes: str = '') -> TransactionMatch:
    match = TransactionMatch.objects.select_for_update().select_related('sale', 'payment').get(pk=match_id)
    prev_status = match.match_status

    sale = match.sale
    payment = match.payment
    match.is_confirmed = True
    match.confirmed_by = actor
    match.confirmed_at = timezone.now()
    if notes:
        match.notes = notes

    if sale.total_amount is not None:
        other_paid = sale.matches.filter(is_confirmed=True).exclude(pk=match.pk).aggregate(
            total=Coalesce(Sum('matched_amount'), Decimal('0.00'))
        )['total']
        remaining_needed = max(Decimal('0.00'), sale.total_amount - other_paid)
        if remaining_needed > Decimal('0') and match.matched_amount > remaining_needed:
            # Cap confirmed allocation to remaining sale balance so excess stays on payment
            match.matched_amount = remaining_needed

        projected = other_paid + match.matched_amount
        tol = _amount_tolerance(sale.total_amount)
        if abs(projected - sale.total_amount) <= tol:
            match.match_status = TransactionMatch.MatchStatus.MATCHED
        elif projected < sale.total_amount - tol:
            match.match_status = TransactionMatch.MatchStatus.PARTIALLY_MATCHED
        else:
            match.match_status = TransactionMatch.MatchStatus.OVERPAID
    else:
        match.match_status = TransactionMatch.MatchStatus.MATCHED

    match.save()
    refresh_sale_and_payment_statuses(sale, payment)

    MatchDecisionHistory.objects.create(
        sale=sale,
        payment=payment,
        match=match,
        action=MatchDecisionHistory.Action.CONFIRMED,
        previous_status=prev_status,
        new_status=match.match_status,
        notes=notes or 'Confirmed in manual review.',
        actor=actor,
    )
    log_audit_event(
        actor,
        action='MATCH',
        entity_type='TransactionMatch',
        entity_id=match.pk,
        summary=f'Confirmed match Sale #{sale.pk} <-> Payment #{payment.pk} ({match.matched_amount})',
        before_data={'match_status': prev_status, 'is_confirmed': False},
        after_data={'match_status': match.match_status, 'is_confirmed': True},
    )
    return match


@transaction.atomic
def reject_match(match_id: int, actor, notes: str = ''):
    match = TransactionMatch.objects.select_for_update().select_related('sale', 'payment').get(pk=match_id)
    sale = match.sale
    payment = match.payment
    prev_status = match.match_status

    MatchDecisionHistory.objects.create(
        sale=sale,
        payment=payment,
        match=None,
        action=MatchDecisionHistory.Action.REJECTED,
        previous_status=prev_status,
        new_status='UNMATCHED',
        notes=notes or 'Rejected suggested match.',
        actor=actor,
    )
    match.delete()
    refresh_sale_and_payment_statuses(sale, payment)
    log_audit_event(
        actor,
        action='UNMATCH',
        entity_type='TransactionMatch',
        entity_id=match_id,
        summary=f'Rejected suggested match between Sale #{sale.pk} and Payment #{payment.pk}',
    )


@transaction.atomic
def create_manual_match(sale_id: int, payment_id: int, matched_amount: Decimal, actor, notes: str = '') -> TransactionMatch:
    sale = UsdtSale.objects.select_for_update().get(pk=sale_id)
    payment = PaymentRecord.objects.select_for_update().get(pk=payment_id)

    match, _ = TransactionMatch.objects.get_or_create(
        sale=sale,
        payment=payment,
        defaults={
            'matched_amount': matched_amount,
            'match_type': TransactionMatch.MatchType.MANUAL,
            'match_status': TransactionMatch.MatchStatus.MATCHED,
            'confidence_score': Decimal('100.00'),
            'criteria_matched': ['Manual Selection'],
            'is_confirmed': True,
            'confirmed_by': actor,
            'confirmed_at': timezone.now(),
            'notes': notes,
        },
    )
    match.matched_amount = matched_amount
    match.match_type = TransactionMatch.MatchType.MANUAL
    match.is_confirmed = True
    match.confirmed_by = actor
    match.confirmed_at = timezone.now()
    if notes:
        match.notes = notes

    if sale.total_amount is not None:
        other_paid = sale.matches.filter(is_confirmed=True).exclude(pk=match.pk).aggregate(
            total=Coalesce(Sum('matched_amount'), Decimal('0.00'))
        )['total']
        projected = other_paid + matched_amount
        tol = _amount_tolerance(sale.total_amount)
        if abs(projected - sale.total_amount) <= tol:
            match.match_status = TransactionMatch.MatchStatus.MATCHED
        elif projected < sale.total_amount - tol:
            match.match_status = TransactionMatch.MatchStatus.PARTIALLY_MATCHED
        else:
            match.match_status = TransactionMatch.MatchStatus.OVERPAID
    else:
        match.match_status = TransactionMatch.MatchStatus.MATCHED

    match.save()
    refresh_sale_and_payment_statuses(sale, payment)

    MatchDecisionHistory.objects.create(
        sale=sale,
        payment=payment,
        match=match,
        action=MatchDecisionHistory.Action.MANUAL_MATCH,
        previous_status=sale.matching_status,
        new_status=match.match_status,
        notes=notes or 'Manually matched by authorized user.',
        actor=actor,
    )
    log_audit_event(
        actor,
        action='MATCH',
        entity_type='TransactionMatch',
        entity_id=match.pk,
        summary=f'Manual match Sale #{sale.pk} <-> Payment #{payment.pk} ({matched_amount})',
        after_data={'sale_id': sale.pk, 'payment_id': payment.pk, 'matched_amount': matched_amount},
    )
    return match


@transaction.atomic
def unmatch_transaction(match_id: int, actor, notes: str = ''):
    match = TransactionMatch.objects.select_for_update().select_related('sale', 'payment').get(pk=match_id)
    sale = match.sale
    payment = match.payment
    prev_status = match.match_status

    MatchDecisionHistory.objects.create(
        sale=sale,
        payment=payment,
        match=None,
        action=MatchDecisionHistory.Action.UNMATCHED,
        previous_status=prev_status,
        new_status='UNMATCHED',
        notes=notes or 'Unmatched manually.',
        actor=actor,
    )
    match.delete()
    refresh_sale_and_payment_statuses(sale, payment)
    log_audit_event(
        actor,
        action='UNMATCH',
        entity_type='TransactionMatch',
        entity_id=match_id,
        summary=f'Unmatched Sale #{sale.pk} from Payment #{payment.pk}',
        before_data={'sale_id': sale.pk, 'payment_id': payment.pk, 'previous_status': prev_status},
    )
