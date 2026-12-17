from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from apps.audit.services import log_audit_event
from .forms import CrmUserCreateForm, ProfileUpdateForm
from .models import User
from .permissions import role_required


class CrmLoginView(LoginView):
    template_name = 'accounts/login.html'
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            self.request,
            action='LOGIN',
            entity_type='User',
            entity_id=self.request.user.pk,
            summary=f'User {self.request.user.username} logged in',
        )
        return response


class CrmLogoutView(LogoutView):
    pass


@login_required
def profile_view(request):
    if request.method == 'POST':
        form = ProfileUpdateForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Profile updated.')
            return redirect('accounts:profile')
    else:
        form = ProfileUpdateForm(instance=request.user)
    return render(request, 'accounts/profile.html', {'form': form})


@role_required(User.Role.ADMIN)
def user_list_view(request):
    users = User.objects.order_by('username')
    if request.method == 'POST':
        form = CrmUserCreateForm(request.POST)
        if form.is_valid():
            new_user = form.save()
            log_audit_event(
                request,
                action='CREATE',
                entity_type='User',
                entity_id=new_user.pk,
                summary=f'Created user {new_user.username} with role {new_user.role}',
                after_data={'username': new_user.username, 'role': new_user.role},
            )
            messages.success(request, f'User {new_user.username} created.')
            return redirect('accounts:user_list')
    else:
        form = CrmUserCreateForm()
    return render(request, 'accounts/user_list.html', {'users': users, 'form': form})


@role_required(User.Role.ADMIN)
@require_POST
def toggle_user_active_view(request, pk):
    target = get_object_or_404(User, pk=pk)
    if target.pk == request.user.pk:
        messages.error(request, 'You cannot deactivate your own account.')
        return redirect('accounts:user_list')
    before = {'is_active': target.is_active}
    target.is_active = not target.is_active
    target.save(update_fields=['is_active'])
    log_audit_event(
        request,
        action='UPDATE',
        entity_type='User',
        entity_id=target.pk,
        summary=f'Toggled active status for {target.username} to {target.is_active}',
        before_data=before,
        after_data={'is_active': target.is_active},
    )
    messages.success(request, f'Updated status for {target.username}.')
    return redirect('accounts:user_list')
