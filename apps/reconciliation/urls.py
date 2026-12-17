from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import api_views, views

app_name = 'reconciliation'

router = DefaultRouter()
router.register(r'api/matches', api_views.TransactionMatchViewSet, basename='match-api')
router.register(r'api/match-history', api_views.MatchHistoryViewSet, basename='match-history-api')

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('reconciliation/queue/', views.review_queue_view, name='queue'),
    path('reconciliation/run/', views.run_matching_view, name='run_matching'),
    path('reconciliation/rebalance-fifo/', views.rebalance_fifo_view, name='rebalance_fifo'),
    path('reconciliation/manual/', views.manual_match_view, name='manual_match'),
    path('reconciliation/match/<int:pk>/confirm/', views.confirm_match_view, name='confirm_match'),
    path('reconciliation/match/<int:pk>/reject/', views.reject_match_view, name='reject_match'),
    path('reconciliation/match/<int:pk>/unmatch/', views.unmatch_view, name='unmatch'),
    path('reconciliation/history/', views.match_history_view, name='history'),
    path('api/dashboard-metrics/', api_views.dashboard_metrics_api, name='dashboard_metrics_api'),
    path('', include(router.urls)),
]
