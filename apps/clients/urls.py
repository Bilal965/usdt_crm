from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import api_views, views

app_name = 'clients'

router = DefaultRouter()
router.register(r'api', api_views.ClientViewSet, basename='client-api')

urlpatterns = [
    path('', views.client_list_view, name='list'),
    path('new/', views.client_create_view, name='create'),
    path('<int:pk>/', views.client_detail_view, name='detail'),
    path('<int:pk>/edit/', views.client_edit_view, name='edit'),
    path('', include(router.urls)),
]
