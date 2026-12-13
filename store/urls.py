from django.urls import path

from . import dashboard_views, views

app_name = 'store'

urlpatterns = [
    path('', views.home_view, name='home'),
    path('products/', views.product_list_view, name='product_list'),
    path('products/<slug:slug>/', views.product_detail_view, name='product_detail'),
    path('categories/', views.category_list_view, name='category_list'),
    path('register/', views.register_view, name='register'),
    path('login/', views.CustomerLoginView.as_view(), name='login'),
    path('logout/', views.CustomerLogoutView.as_view(), name='logout'),
    path('account/', views.account_view, name='account'),
    path('cart/', views.cart_detail_view, name='cart_detail'),
    path('cart/add/<slug:slug>/', views.cart_add_view, name='cart_add'),
    path('cart/update/<int:item_id>/', views.cart_update_view, name='cart_update'),
    path('cart/remove/<int:item_id>/', views.cart_remove_view, name='cart_remove'),
    path('wishlist/', views.wishlist_detail_view, name='wishlist_detail'),
    path('wishlist/toggle/<slug:slug>/', views.wishlist_toggle_view, name='wishlist_toggle'),
    path('wishlist/remove/<int:item_id>/', views.wishlist_remove_view, name='wishlist_remove'),
    path('wishlist/move-to-cart/<int:item_id>/', views.wishlist_move_to_cart_view, name='wishlist_move_to_cart'),
    path('addresses/', views.address_list_view, name='address_list'),
    path('addresses/add/', views.address_create_view, name='address_create'),
    path('addresses/<int:pk>/edit/', views.address_edit_view, name='address_edit'),
    path('addresses/<int:pk>/delete/', views.address_delete_view, name='address_delete'),
    path('addresses/<int:pk>/set-default/', views.address_set_default_view, name='address_set_default'),
    path('checkout/', views.checkout_view, name='checkout'),
    path('orders/', views.order_list_view, name='order_list'),
    path('orders/<str:order_number>/', views.order_detail_view, name='order_detail'),
    path('orders/<str:order_number>/confirmation/', views.order_confirmation_view, name='order_confirmation'),
    # Staff Admin Dashboard & Management
    path('dashboard/', dashboard_views.admin_dashboard_view, name='admin_dashboard'),
    path('dashboard/inventory/', dashboard_views.admin_inventory_view, name='admin_inventory'),
    path('dashboard/inventory/<int:pk>/stock/', dashboard_views.admin_update_stock_view, name='admin_update_stock'),
    path('dashboard/inventory/<int:pk>/toggle/', dashboard_views.admin_toggle_product_flag_view, name='admin_toggle_product_flag'),
    path('dashboard/customers/', dashboard_views.admin_customers_view, name='admin_customers'),
    path('dashboard/customers/<int:user_id>/', dashboard_views.admin_customer_detail_view, name='admin_customer_detail'),
    path('dashboard/orders/', dashboard_views.admin_orders_view, name='admin_orders'),
    path('dashboard/orders/<str:order_number>/', dashboard_views.admin_order_detail_view, name='admin_order_detail'),
    path('dashboard/orders/<str:order_number>/update/', dashboard_views.admin_order_update_view, name='admin_order_update'),
]
