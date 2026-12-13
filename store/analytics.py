from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce, TruncDate, TruncMonth
from django.utils import timezone

from .models import Order, OrderItem, Product

User = get_user_model()

LOW_STOCK_THRESHOLD = 5
ZERO_DECIMAL = Decimal('0.00')


def get_dashboard_metrics() -> dict:
    """Compute core KPI metrics for the staff admin dashboard using SQL aggregations."""
    product_stats = Product.objects.aggregate(
        total_products=Count('id'),
        active_products=Count('id', filter=Q(is_active=True)),
        low_stock_count=Count('id', filter=Q(stock__gt=0, stock__lte=LOW_STOCK_THRESHOLD)),
        out_of_stock_count=Count('id', filter=Q(stock=0)),
    )

    total_customers = User.objects.filter(is_staff=False, is_superuser=False).count()

    order_stats = Order.objects.aggregate(
        total_orders=Count('id'),
        pending_orders=Count('id', filter=Q(status=Order.Status.PENDING)),
        delivered_orders=Count('id', filter=Q(status=Order.Status.DELIVERED)),
        cancelled_orders=Count('id', filter=Q(status=Order.Status.CANCELLED)),
        # Total value of non-cancelled orders (includes COD orders awaiting payment collection)
        gross_order_value=Coalesce(
            Sum('total_amount', filter=~Q(status=Order.Status.CANCELLED)),
            ZERO_DECIMAL,
        ),
        # Collected revenue: strictly Paid and not Pending/Cancelled
        collected_revenue=Coalesce(
            Sum(
                'total_amount',
                filter=Q(payment_status=Order.PaymentStatus.PAID)
                & ~Q(status__in=[Order.Status.PENDING, Order.Status.CANCELLED]),
            ),
            ZERO_DECIMAL,
        ),
        cod_pending_collection=Coalesce(
            Sum(
                'total_amount',
                filter=Q(payment_status=Order.PaymentStatus.PENDING)
                & ~Q(status=Order.Status.CANCELLED),
            ),
            ZERO_DECIMAL,
        ),
    )

    return {
        **product_stats,
        'total_customers': total_customers,
        **order_stats,
        'low_stock_threshold': LOW_STOCK_THRESHOLD,
    }


def get_sales_analytics(days: int = 14, months: int = 12) -> dict:
    """Return daily sales, monthly sales, best-selling products, and recent orders."""
    now = timezone.now()
    day_cutoff = now - timedelta(days=days)
    month_cutoff = now - timedelta(days=months * 31)

    non_cancelled = ~Q(status=Order.Status.CANCELLED)
    collected_filter = Q(payment_status=Order.PaymentStatus.PAID) & ~Q(
        status__in=[Order.Status.PENDING, Order.Status.CANCELLED]
    )

    daily_sales = list(
        Order.objects.filter(created_at__gte=day_cutoff)
        .annotate(period=TruncDate('created_at'))
        .values('period')
        .annotate(
            order_count=Count('id'),
            non_cancelled_count=Count('id', filter=non_cancelled),
            order_total=Coalesce(Sum('total_amount', filter=non_cancelled), ZERO_DECIMAL),
            paid_revenue=Coalesce(Sum('total_amount', filter=collected_filter), ZERO_DECIMAL),
        )
        .order_by('-period')
    )

    monthly_sales = list(
        Order.objects.filter(created_at__gte=month_cutoff)
        .annotate(period=TruncMonth('created_at'))
        .values('period')
        .annotate(
            order_count=Count('id'),
            non_cancelled_count=Count('id', filter=non_cancelled),
            order_total=Coalesce(Sum('total_amount', filter=non_cancelled), ZERO_DECIMAL),
            paid_revenue=Coalesce(Sum('total_amount', filter=collected_filter), ZERO_DECIMAL),
        )
        .order_by('-period')
    )

    line_total_expr = ExpressionWrapper(
        F('unit_price') * F('quantity'),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )

    best_selling_products = list(
        OrderItem.objects.exclude(order__status=Order.Status.CANCELLED)
        .values('product_id', 'product__name', 'product__sku', 'product__slug', 'product__stock')
        .annotate(
            units_sold=Coalesce(Sum('quantity'), 0),
            gross_sales=Coalesce(Sum(line_total_expr), ZERO_DECIMAL),
        )
        .order_by('-units_sold', '-gross_sales')[:10]
    )

    recent_orders = list(
        Order.objects.select_related('user').order_by('-created_at')[:10]
    )

    low_stock_alerts = list(
        Product.objects.filter(stock__lte=LOW_STOCK_THRESHOLD)
        .select_related('category')
        .order_by('stock', 'name')[:10]
    )

    return {
        'daily_sales': daily_sales,
        'monthly_sales': monthly_sales,
        'best_selling_products': best_selling_products,
        'recent_orders': recent_orders,
        'low_stock_alerts': low_stock_alerts,
    }


def get_customer_summaries(search_query: str = ''):
    """Return non-staff customer queryset annotated with order counts and total value."""
    customers = User.objects.filter(is_staff=False, is_superuser=False).only(
        'id',
        'username',
        'first_name',
        'last_name',
        'email',
        'date_joined',
        'is_active',
    )
    if search_query:
        customers = customers.filter(
            Q(username__icontains=search_query)
            | Q(first_name__icontains=search_query)
            | Q(last_name__icontains=search_query)
            | Q(email__icontains=search_query)
        )

    return customers.annotate(
        order_count=Count('orders', distinct=True),
        total_order_value=Coalesce(
            Sum('orders__total_amount', filter=~Q(orders__status=Order.Status.CANCELLED)),
            ZERO_DECIMAL,
        ),
        paid_order_value=Coalesce(
            Sum(
                'orders__total_amount',
                filter=Q(orders__payment_status=Order.PaymentStatus.PAID)
                & ~Q(orders__status__in=[Order.Status.PENDING, Order.Status.CANCELLED]),
            ),
            ZERO_DECIMAL,
        ),
    ).order_by('-date_joined')
