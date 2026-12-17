from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import api_views, views

app_name = 'sales'

router = DefaultRouter()
router.register(r'api', api_views.UsdtSaleViewSet, basename='sale-api')

urlpatterns = [
    path('', views.sale_list_view, name='list'),
    path('new/', views.sale_create_view, name='create'),
    path('<int:pk>/', views.sale_detail_view, name='detail'),
    path('<int:pk>/edit/', views.sale_edit_view, name='edit'),
    path('', include(router.urls)),
]
