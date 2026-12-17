from decimal import Decimal
from datetime import date, datetime
from .models import AuditLog


def _json_safe(obj):
    if obj is None:
        return None
    if isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj]
    return str(obj)


def _extract_ip(request):
    if request is None:
        return None
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def log_audit_event(
    request_or_user,
    action: str,
    entity_type: str,
    entity_id='',
    summary: str = '',
    before_data=None,
    after_data=None,
):
    actor = None
    ip_address = None

    if hasattr(request_or_user, 'user'):
        if request_or_user.user and request_or_user.user.is_authenticated:
            actor = request_or_user.user
        ip_address = _extract_ip(request_or_user)
    elif getattr(request_or_user, 'is_authenticated', False):
        actor = request_or_user

    return AuditLog.objects.create(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id or ''),
        summary=summary,
        before_data=_json_safe(before_data),
        after_data=_json_safe(after_data),
        ip_address=ip_address,
    )
