from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render
from apps.accounts.models import User
from apps.accounts.permissions import role_required
from .models import AuditLog


@role_required(User.Role.ADMIN, User.Role.MANAGER)
def audit_list_view(request):
    qs = AuditLog.objects.select_related('actor').all()
    q = request.GET.get('q', '').strip()
    action = request.GET.get('action', '').strip()
    entity_type = request.GET.get('entity_type', '').strip()

    if q:
        qs = qs.filter(Q(summary__icontains=q) | Q(entity_id__icontains=q) | Q(actor__username__icontains=q))
    if action:
        qs = qs.filter(action=action)
    if entity_type:
        qs = qs.filter(entity_type=entity_type)

    paginator = Paginator(qs, 50)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(
        request,
        'audit/list.html',
        {
            'page_obj': page_obj,
            'action_choices': AuditLog.ACTION_CHOICES,
            'q': q,
            'selected_action': action,
            'selected_entity': entity_type,
        },
    )
