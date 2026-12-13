from django import forms
from django.contrib import admin, messages
from django.utils.html import format_html

from .models import (
    Cart,
    CartItem,
    Category,
    Order,
    OrderItem,
    Product,
    ShippingAddress,
    Wishlist,
    WishlistItem,
)
from .orders import can_transition_order_status, transition_order_status

admin.site.site_header = 'ShopSphere Administration'
admin.site.site_title = 'ShopSphere Admin'
admin.site.index_title = 'Catalog, Inventory & Order Management'


class StockLevelFilter(admin.SimpleListFilter):
    """Filter products in Django Admin by inventory health."""

    title = 'stock level'
    parameter_name = 'stock_level'

    def lookups(self, request, model_admin):
        return (
            ('healthy', 'In Stock (> 5)'),
            ('low', 'Low Stock (1 - 5)'),
            ('out', 'Out of Stock (0)'),
        )

    def queryset(self, request, queryset):
        if self.value() == 'healthy':
            return queryset.filter(stock__gt=5)
        if self.value() == 'low':
            return queryset.filter(stock__gt=0, stock__lte=5)
        if self.value() == 'out':
            return queryset.filter(stock=0)
        return queryset


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'is_active', 'created_at')
    list_filter = ('is_active', 'created_at')
    search_fields = ('name', 'description')
    prepopulated_fields = {'slug': ('name',)}
    ordering = ('name',)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'sku',
        'category',
        'price',
        'stock',
        'stock_status_badge',
        'rating',
        'is_active',
        'is_featured',
        'updated_at',
    )
    list_filter = ('is_active', 'is_featured', StockLevelFilter, 'category', 'created_at')
    search_fields = ('name', 'sku', 'short_description', 'description', 'category__name')
    list_editable = ('price', 'stock', 'is_active', 'is_featured')
    prepopulated_fields = {'slug': ('name',)}
    autocomplete_fields = ('category',)
    readonly_fields = ('created_at', 'updated_at')
    actions = ('activate_products', 'deactivate_products', 'feature_products', 'unfeature_products')

    @admin.display(description='Inventory Status')
    def stock_status_badge(self, obj):
        if obj.stock == 0:
            return format_html('<span style="color:#dc2626;font-weight:600;">Out of Stock</span>')
        if obj.stock <= 5:
            return format_html('<span style="color:#d97706;font-weight:600;">Low ({})</span>', obj.stock)
        return format_html('<span style="color:#059669;font-weight:600;">In Stock</span>')

    @admin.action(description='Mark selected products as active', permissions=('change',))
    def activate_products(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} product(s) marked active.', messages.SUCCESS)

    @admin.action(description='Mark selected products as inactive', permissions=('change',))
    def deactivate_products(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} product(s) marked inactive.', messages.INFO)

    @admin.action(description='Mark selected products as featured', permissions=('change',))
    def feature_products(self, request, queryset):
        updated = queryset.update(is_featured=True)
        self.message_user(request, f'{updated} product(s) marked featured.', messages.SUCCESS)

    @admin.action(description='Remove featured flag from selected products', permissions=('change',))
    def unfeature_products(self, request, queryset):
        updated = queryset.update(is_featured=False)
        self.message_user(request, f'{updated} product(s) unfeatured.', messages.INFO)


@admin.register(ShippingAddress)
class ShippingAddressAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'user', 'city', 'state', 'country', 'is_default')
    list_filter = ('is_default', 'country', 'state')
    search_fields = ('full_name', 'user__username', 'user__email', 'address_line_1', 'city', 'postal_code')
    autocomplete_fields = ('user',)


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0
    autocomplete_fields = ('product',)
    readonly_fields = ('added_at', 'updated_at')


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'session_key', 'created_at', 'updated_at')
    list_filter = ('created_at', 'updated_at')
    search_fields = ('user__username', 'user__email', 'session_key')
    autocomplete_fields = ('user',)
    inlines = (CartItemInline,)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    list_display = ('cart', 'product', 'quantity', 'added_at')
    list_filter = ('added_at',)
    search_fields = ('cart__user__username', 'cart__session_key', 'product__name')
    autocomplete_fields = ('cart', 'product')


class WishlistItemInline(admin.TabularInline):
    model = WishlistItem
    extra = 0
    autocomplete_fields = ('product',)
    readonly_fields = ('added_at',)


@admin.register(Wishlist)
class WishlistAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'created_at', 'updated_at')
    list_filter = ('created_at',)
    search_fields = ('user__username', 'user__email')
    autocomplete_fields = ('user',)
    inlines = (WishlistItemInline,)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ('wishlist', 'product', 'added_at')
    list_filter = ('added_at',)
    search_fields = ('wishlist__user__username', 'product__name')
    autocomplete_fields = ('wishlist', 'product')


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    autocomplete_fields = ('product',)
    readonly_fields = ('product_name', 'unit_price', 'quantity', 'line_total_display')

    @admin.display(description='Line Total')
    def line_total_display(self, obj):
        if obj.pk and obj.unit_price is not None and obj.quantity is not None:
            return f'₹{obj.line_total}'
        return '—'


class OrderAdminForm(forms.ModelForm):
    """Validate order status transitions in Django Admin."""

    class Meta:
        model = Order
        fields = '__all__'

    def clean_status(self):
        new_status = self.cleaned_data.get('status')
        if self.instance and self.instance.pk and new_status != self.instance.status:
            if not can_transition_order_status(self.instance.status, new_status):
                raise forms.ValidationError(
                    f'Cannot transition order from {self.instance.get_status_display()} '
                    f'to {Order.Status(new_status).label}.'
                )
        return new_status


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    form = OrderAdminForm
    list_display = (
        'order_number',
        'user',
        'shipping_full_name',
        'status',
        'payment_method',
        'payment_status',
        'subtotal',
        'shipping_cost',
        'total_amount',
        'created_at',
    )
    list_filter = ('status', 'payment_status', 'payment_method', 'created_at', 'shipping_country')
    search_fields = (
        'order_number',
        'user__username',
        'user__email',
        'shipping_full_name',
        'shipping_phone',
        'shipping_city',
        'shipping_postal_code',
    )
    list_editable = ('payment_status',)
    autocomplete_fields = ('user', 'shipping_address')
    inlines = (OrderItemInline,)
    readonly_fields = ('order_number', 'subtotal', 'shipping_cost', 'total_amount', 'created_at', 'updated_at')
    actions = (
        'action_confirm_orders',
        'action_process_orders',
        'action_ship_orders',
        'action_deliver_orders',
        'action_cancel_orders',
        'action_mark_payment_paid',
    )
    fieldsets = (
        (
            'Order Summary',
            {
                'fields': ('order_number', 'user', 'status', 'notes'),
            },
        ),
        (
            'Payment & Totals',
            {
                'fields': ('payment_method', 'payment_status', 'subtotal', 'shipping_cost', 'total_amount'),
            },
        ),
        (
            'Shipping Address Snapshot',
            {
                'fields': (
                    'shipping_address',
                    'shipping_full_name',
                    'shipping_phone',
                    'shipping_address_line_1',
                    'shipping_address_line_2',
                    'shipping_city',
                    'shipping_state',
                    'shipping_postal_code',
                    'shipping_country',
                ),
            },
        ),
        (
            'Timestamps',
            {
                'fields': ('created_at', 'updated_at'),
            },
        ),
    )

    def _run_bulk_status_transition(self, request, queryset, target_status: str):
        updated_count = 0
        skipped_numbers = []
        for order in queryset:
            if order.status == target_status:
                continue
            ok, _ = transition_order_status(order, target_status)
            if ok:
                updated_count += 1
            else:
                skipped_numbers.append(order.order_number)

        target_label = Order.Status(target_status).label
        if updated_count:
            self.message_user(
                request,
                f'{updated_count} order(s) transitioned to {target_label}.',
                messages.SUCCESS,
            )
        if skipped_numbers:
            self.message_user(
                request,
                f'Skipped invalid transition to {target_label} for: {", ".join(skipped_numbers)}.',
                messages.WARNING,
            )

    @admin.action(description='Move selected orders to Confirmed', permissions=('change',))
    def action_confirm_orders(self, request, queryset):
        self._run_bulk_status_transition(request, queryset, Order.Status.CONFIRMED)

    @admin.action(description='Move selected orders to Processing', permissions=('change',))
    def action_process_orders(self, request, queryset):
        self._run_bulk_status_transition(request, queryset, Order.Status.PROCESSING)

    @admin.action(description='Move selected orders to Shipped', permissions=('change',))
    def action_ship_orders(self, request, queryset):
        self._run_bulk_status_transition(request, queryset, Order.Status.SHIPPED)

    @admin.action(description='Move selected orders to Delivered', permissions=('change',))
    def action_deliver_orders(self, request, queryset):
        self._run_bulk_status_transition(request, queryset, Order.Status.DELIVERED)

    @admin.action(description='Cancel selected orders (restores stock)', permissions=('change',))
    def action_cancel_orders(self, request, queryset):
        self._run_bulk_status_transition(request, queryset, Order.Status.CANCELLED)

    @admin.action(description='Mark payment status as Paid (non-cancelled orders)', permissions=('change',))
    def action_mark_payment_paid(self, request, queryset):
        eligible = queryset.exclude(status__in=[Order.Status.PENDING, Order.Status.CANCELLED])
        skipped = queryset.count() - eligible.count()
        updated = eligible.update(payment_status=Order.PaymentStatus.PAID)
        if updated:
            self.message_user(request, f'{updated} order(s) marked as Paid.', messages.SUCCESS)
        if skipped:
            self.message_user(
                request,
                f'Skipped {skipped} pending/cancelled order(s) — confirm order before marking Paid.',
                messages.WARNING,
            )


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ('order', 'product_name', 'unit_price', 'quantity')
    list_filter = ('order__status',)
    search_fields = ('order__order_number', 'product_name', 'product__name')
    autocomplete_fields = ('order', 'product')
