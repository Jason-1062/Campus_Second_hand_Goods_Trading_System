from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from trading import views as trading_views

urlpatterns = [
    # 自定义管理员统计与操作页面：必须放在 Django admin 之前，否则会被 admin/ 前缀吞掉
    path('admin/stats', trading_views.admin_stats, name='admin_stats_no_slash'),
    path('admin/stats/', trading_views.admin_stats, name='admin_stats'),
    path('admin/items/<int:pk>/delist/', trading_views.admin_delist_item, name='admin_delist_item'),
    path('admin/transactions/<int:pk>/force-cancel/', trading_views.admin_force_cancel_transaction, name='admin_force_cancel_transaction'),
    path('', include('trading.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
