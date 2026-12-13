from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .analytics import (
    LOW_STOCK_THRESHOLD,
    get_customer_summaries,
    get_dashboard_metrics,
    get_sales_analytics,
)
from .models import Category, Order, Product
from .orders import get_allowed_next_statuses, transition_order_status

User = get_user_model()


def staff_required(perm: str | None = None):
    """Require an authenticated active staff user (and optional Django permission)."""
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
            if not (request.user.is_active and request.user.is_staff):
                raise PermissionDenied('Staff access is required to view the admin dashboard.')
            if perm and not request.user.has_perm(perm):
                raise PermissionDenied(f'Permission "{perm}" is required for this action.')
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator


def _safe_dashboard_redirect(request, fallback_url_name: str):
    next_url = request.POST.get('next', '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect(fallback_url_name)


@staff_required()
def admin_dashboard_view(request):
    """Display the ShopSphere staff analytics & operations overview."""
    metrics = get_dashboard_metrics()
    analytics = get_sales_analytics()
    context = {
        'active_tab': 'overview',
        'metrics': metrics,
        **analytics,
    }
    return render(request, 'store/admin_dashboard/overview.html', context)


@staff_required()
def admin_inventory_view(request):
    """Display filterable inventory table with low-stock, out-of-stock, and active/featured filters."""
    products = Product.objects.select_related('category').order_by('stock', 'name')
    categories = list(Category.objects.order_by('name'))

    query = request.GET.get('q', '').strip()
    stock_level = request.GET.get('stock_level', '').strip()
    active_filter = request.GET.get('active', '').strip()
    featured_filter = request.GET.get('featured', '').strip()
    category_slug = request.GET.get('category', '').strip()

    if query:
        products = products.filter(
            Q(name__icontains=query)
            | Q(sku__icontains=query)
            | Q(category__name__icontains=query)
        )

    if stock_level == 'low':
        products = products.filter(stock__gt=0, stock__lte=LOW_STOCK_THRESHOLD)
    elif stock_level == 'out':
        products = products.filter(stock=0)
    elif stock_level == 'alerts':
        products = products.filter(stock__lte=LOW_STOCK_THRESHOLD)
    elif stock_level == 'healthy':
        products = products.filter(stock__gt=LOW_STOCK_THRESHOLD)

    if active_filter == 'active':
        products = products.filter(is_active=True)
    elif active_filter == 'inactive':
        products = products.filter(is_active=False)

    if featured_filter == 'featured':
        products = products.filter(is_featured=True)
    elif featured_filter == 'standard':
        products = products.filter(is_featured=False)

    if category_slug:
        products = products.filter(category__slug=category_slug)

    inventory_stats = Product.objects.aggregate(
        total=Count('id'),
        low_stock=Count('id', filter=Q(stock__gt=0, stock__lte=LOW_STOCK_THRESHOLD)),
        out_of_stock=Count('id', filter=Q(stock=0)),
        inactive=Count('id', filter=Q(is_active=False)),
    )

    paginator = Paginator(products, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'active_tab': 'inventory',
        'page_obj': page_obj,
        'products': page_obj.object_list,
        'categories': categories,
        'inventory_stats': inventory_stats,
        'query': query,
        'stock_level': stock_level,
        'active_filter': active_filter,
        'featured_filter': featured_filter,
        'category_slug': category_slug,
        'low_stock_threshold': LOW_STOCK_THRESHOLD,
        'can_change_product': request.user.has_perm('store.change_product'),
    }
    return render(request, 'store/admin_dashboard/inventory.html', context)


@staff_required('store.change_product')
@require_POST
def admin_update_stock_view(request, pk):
    """Safely validate and update product stock for authorized staff."""
    product = get_object_or_404(Product, pk=pk)
    raw_stock = request.POST.get('stock', '').strip()
    try:
        new_stock = int(raw_stock)
    except (TypeError, ValueError):
        messages.error(request, f'Invalid stock value for "{product.name}". Enter a whole number.')
        return _safe_dashboard_redirect(request, 'store:admin_inventory')

    if new_stock < 0:
        messages.error(request, f'Stock for "{product.name}" cannot be negative.')
        return _safe_dashboard_redirect(request, 'store:admin_inventory')

    with transaction.atomic():
        product.stock = new_stock
        product.save(update_fields=['stock', 'updated_at'])

    messages.success(request, f'Updated stock for "{product.name}" to {new_stock} unit(s).')
    return _safe_dashboard_redirect(request, 'store:admin_inventory')


@staff_required('store.change_product')
@require_POST
def admin_toggle_product_flag_view(request, pk):
    """Toggle is_active or is_featured on a product for authorized staff."""
    product = get_object_or_404(Product, pk=pk)
    flag = request.POST.get('flag', '').strip()
    if flag not in ('is_active', 'is_featured'):
        messages.error(request, 'Invalid product flag requested.')
        return _safe_dashboard_redirect(request, 'store:admin_inventory')

    new_val = not getattr(product, flag)
    setattr(product, flag, new_val)
    product.save(update_fields=[flag, 'updated_at'])
    label = 'Active' if flag == 'is_active' else 'Featured'
    state = 'enabled' if new_val else 'disabled'
    messages.success(request, f'{label} status {state} for "{product.name}".')
    return _safe_dashboard_redirect(request, 'store:admin_inventory')


@staff_required()
def admin_customers_view(request):
    """Display non-staff customers with order counts and total order value."""
    query = request.GET.get('q', '').strip()
    customers = get_customer_summaries(query)
    paginator = Paginator(customers, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'active_tab': 'customers',
        'page_obj': page_obj,
        'customers': page_obj.object_list,
        'query': query,
        'total_customers': paginator.count,
    }
    return render(request, 'store/admin_dashboard/customers.html', context)


@staff_required()
def admin_customer_detail_view(request, user_id):
    """Display a customer's safe profile summary and full order history."""
    customer = get_object_or_404(
        get_customer_summaries().filter(pk=user_id)
    )
    orders = list(
        Order.objects.filter(user=customer)
        .prefetch_related('items')
        .order_by('-created_at')
    )
    address_count = customer.shipping_addresses.count()

    context = {
        'active_tab': 'customers',
        'customer': customer,
        'orders': orders,
        'address_count': address_count,
    }
    return render(request, 'store/admin_dashboard/customer_detail.html', context)


@staff_required()
def admin_orders_view(request):
    """Display searchable, filterable customer orders for staff management."""
    orders = Order.objects.select_related('user').prefetch_related('items').order_by('-created_at')

    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    payment_status_filter = request.GET.get('payment_status', '').strip()

    if query:
        orders = orders.filter(
            Q(order_number__icontains=query)
            | Q(user__username__icontains=query)
            | Q(user__email__icontains=query)
            | Q(shipping_full_name__icontains=query)
            | Q(shipping_phone__icontains=query)
        )

    if status_filter in Order.Status.values:
        orders = orders.filter(status=status_filter)
    else:
        status_filter = ''

    if payment_status_filter in Order.PaymentStatus.values:
        orders = orders.filter(payment_status=payment_status_filter)
    else:
        payment_status_filter = ''

    paginator = Paginator(orders, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'active_tab': 'orders',
        'page_obj': page_obj,
        'orders': page_obj.object_list,
        'query': query,
        'status_filter': status_filter,
        'payment_status_filter': payment_status_filter,
        'status_choices': Order.Status.choices,
        'payment_status_choices': Order.PaymentStatus.choices,
        'total_orders': paginator.count,
        'can_change_order': request.user.has_perm('store.change_order'),
    }
    return render(request, 'store/admin_dashboard/orders.html', context)


@staff_required()
def admin_order_detail_view(request, order_number):
    """Display full order details and safe status management controls for staff."""
    order = get_object_or_404(
        Order.objects.select_related('user').prefetch_related('items__product'),
        order_number=order_number,
    )
    context = {
        'active_tab': 'orders',
        'order': order,
        'allowed_next_statuses': get_allowed_next_statuses(order.status),
        'payment_status_choices': Order.PaymentStatus.choices,
        'can_change_order': request.user.has_perm('store.change_order'),
    }
    return render(request, 'store/admin_dashboard/order_detail.html', context)


@staff_required('store.change_order')
@require_POST
def admin_order_update_view(request, order_number):
    """Validate and update order status and/or payment status safely."""
    order = get_object_or_404(Order, order_number=order_number)
    new_status = request.POST.get('status', '').strip()
    new_payment_status = request.POST.get('payment_status', '').strip()

    if new_status and new_status != order.status:
        ok, msg = transition_order_status(order, new_status)
        if ok:
            messages.success(request, msg)
        else:
            messages.error(request, msg)
            return redirect('store:admin_order_detail', order_number=order.order_number)

    if new_payment_status and new_payment_status != order.payment_status:
        if new_payment_status not in Order.PaymentStatus.values:
            messages.error(request, 'Invalid payment status selected.')
            return redirect('store:admin_order_detail', order_number=order.order_number)

        order.refresh_from_db()
        if new_payment_status == Order.PaymentStatus.PAID and order.status in (
            Order.Status.PENDING,
            Order.Status.CANCELLED,
        ):
            messages.error(
                request,
                'Cannot mark payment as Paid while order is Pending or Cancelled.',
            )
            return redirect('store:admin_order_detail', order_number=order.order_number)

        order.payment_status = new_payment_status
        order.save(update_fields=['payment_status', 'updated_at'])
        messages.success(
            request,
            f'Payment status for {order.order_number} updated to {order.get_payment_status_display()}.',
        )

    return redirect(reverse('store:admin_order_detail', kwargs={'order_number': order.order_number}))
