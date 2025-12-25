from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    path('', views.IndexView.as_view(), name='index'),
    path('register/', views.register, name='register'),
    path('login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(next_page='index'), name='logout'),
    
    path('item/<int:pk>/', views.ItemDetailView.as_view(), name='item_detail'),
    path('item/publish/', views.PublishItemView.as_view(), name='publish_item'),
    path('item/<int:pk>/edit/', views.EditItemView.as_view(), name='edit_item'),
    path('item/<int:pk>/delist/', views.delist_item, name='delist_item'),
    path('item/<int:pk>/toggle-status/', views.toggle_item_status, name='toggle_item_status'),
    path('item/<int:pk>/delete/', views.delete_item, name='delete_item'),
    
    path('cart/', views.view_cart, name='cart'),
    path('cart/add/<int:pk>/', views.add_to_cart, name='add_to_cart'),
    path('cart/remove/<int:pk>/', views.remove_from_cart, name='remove_from_cart'),
    path('cart/checkout/', views.bulk_checkout, name='cart_bulk_checkout'),
    
    path('order/create/<int:pk>/', views.create_order, name='create_order'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('upgrade/', views.upgrade_profile, name='upgrade_profile'),
    # 自定义管理员统计与操作路由在 campus_trading/urls.py 中定义，避免与 Django admin/ 前缀冲突
    
    path('transaction/<int:pk>/confirm/', views.confirm_transaction, name='confirm_transaction'),
    path('transaction/<int:pk>/cancel/', views.cancel_transaction, name='cancel_transaction'),
    path('transaction/<int:pk>/complete/', views.complete_transaction, name='complete_transaction'),
    path('chat/', views.chat_inbox, name='chat_inbox'),
    path('chat/<int:pk>/', views.chat_thread, name='chat_thread'),
    path('chat/<int:pk>/poll/', views.chat_poll, name='chat_poll'),
    path('chat/start/<int:item_id>/', views.start_chat, name='start_chat'),
    path('search/', views.SearchView.as_view(), name='search'),
    path('chat/<int:pk>/items/', views.chat_other_items, name='chat_other_items'),
]