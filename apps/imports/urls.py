from django.urls import path
from . import views

app_name = 'imports'

urlpatterns = [
    path('', views.batch_list_view, name='list'),
    path('upload/', views.upload_view, name='upload'),
    path('reset-all/', views.reset_all_data_view, name='reset_all'),
    path('<int:pk>/map/', views.map_columns_view, name='map_columns'),
    path('<int:pk>/', views.batch_detail_view, name='batch_detail'),
]
