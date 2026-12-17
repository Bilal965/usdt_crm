from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import api_views, views

app_name = 'payments'

router = DefaultRouter()
router.register(r'api', api_views.PaymentRecordViewSet, basename='payment-api')

urlpatterns = [
    path('', views.payment_list_view, name='list'),
    path('new/', views.payment_create_view, name='create'),
    path('<int:pk>/', views.payment_detail_view, name='detail'),
    path('<int:pk>/edit/', views.payment_edit_view, name='edit'),
    path('', include(router.urls)),
]
