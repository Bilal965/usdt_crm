from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', views.CrmLoginView.as_view(), name='login'),
    path('logout/', views.CrmLogoutView.as_view(), name='logout'),
    path('profile/', views.profile_view, name='profile'),
    path('users/', views.user_list_view, name='user_list'),
    path('users/<int:pk>/toggle/', views.toggle_user_active_view, name='user_toggle'),
]
