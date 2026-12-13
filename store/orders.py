from decimal import Decimal

from django.db import transaction
from django.db.models import F

from .cart import FLAT_SHIPPING_FEE, FREE_SHIPPING_THRESHOLD
from .models import Cart, Order, OrderItem, Product, ShippingAddress


class OrderPlacementError(Exception):
    """Domain error raised when a checkout attempt fails stock or cart validation."""


def calculate_order_totals(subtotal: Decimal) -> tuple[Decimal, Decimal]:
    """Compute server-authoritative shipping cost and total amount from a Decimal subtotal."""
    if subtotal <= Decimal('0.00') or subtotal >= FREE_SHIPPING_THRESHOLD:
        shipping_cost = Decimal('0.00')
    else:
        shipping_cost = FLAT_SHIPPING_FEE
    return shipping_cost, subtotal + shipping_cost


def place_cod_order(
    *,
    user,
    cart: Cart,
    shipping_address: ShippingAddress,
    notes: str = '',
) -> Order:
    """Create a COD order atomically, snapshot items & address, reduce stock, and clear cart."""
    if shipping_address.user_id != user.id:
        raise OrderPlacementError('Selected shipping address does not belong to your account.')

    with transaction.atomic():
        cart_items = list(
            cart.items.select_related('product', 'product__category').order_by('id')
        )
        if not cart_items:
            raise OrderPlacementError('Your shopping cart is empty.')

        product_ids = [item.product_id for item in cart_items]
        products_by_id = {
            product.id: product
            for product in Product.objects.select_for_update()
            .select_related('category')
            .filter(id__in=product_ids)
        }

        subtotal = Decimal('0.00')
        validated_lines = []

        for item in cart_items:
            product = products_by_id.get(item.product_id)
            if product is None or not product.is_active or not product.category.is_active:
                raise OrderPlacementError(
                    f'"{item.product.name}" is no longer available. Please remove it from your cart before checking out.'
                )
            if item.quantity < 1:
                raise OrderPlacementError(f'Invalid quantity for "{product.name}".')
            if product.stock < item.quantity:
                if product.stock == 0:
                    raise OrderPlacementError(
                        f'"{product.name}" is out of stock. Please remove it from your cart.'
                    )
                raise OrderPlacementError(
                    f'Insufficient stock for "{product.name}". Only {product.stock} unit(s) available.'
                )

            subtotal += product.price * item.quantity
            validated_lines.append((product, item.quantity))

        shipping_cost, total_amount = calculate_order_totals(subtotal)

        order = Order.objects.create(
            user=user,
            shipping_address=shipping_address,
            shipping_full_name=shipping_address.full_name,
            shipping_phone=shipping_address.phone,
            shipping_address_line_1=shipping_address.address_line_1,
            shipping_address_line_2=shipping_address.address_line_2,
            shipping_city=shipping_address.city,
            shipping_state=shipping_address.state,
            shipping_postal_code=shipping_address.postal_code,
            shipping_country=shipping_address.country,
            status=Order.Status.PENDING,
            payment_method=Order.PaymentMethod.COD,
            payment_status=Order.PaymentStatus.PENDING,
            subtotal=subtotal,
            shipping_cost=shipping_cost,
            total_amount=total_amount,
            notes=notes.strip(),
        )

        OrderItem.objects.bulk_create([
            OrderItem(
                order=order,
                product=product,
                product_name=product.name,
                unit_price=product.price,
                quantity=quantity,
            )
            for product, quantity in validated_lines
        ])

        for product, quantity in validated_lines:
            updated = Product.objects.filter(pk=product.pk, stock__gte=quantity).update(
                stock=F('stock') - quantity
            )
            if updated != 1:
                raise OrderPlacementError(
                    f'Insufficient stock for "{product.name}" while finalizing your order.'
                )

        cart.items.all().delete()

    return order


ALLOWED_ORDER_STATUS_TRANSITIONS = {
    Order.Status.PENDING: {Order.Status.CONFIRMED, Order.Status.CANCELLED},
    Order.Status.CONFIRMED: {Order.Status.PROCESSING, Order.Status.CANCELLED},
    Order.Status.PROCESSING: {Order.Status.SHIPPED, Order.Status.CANCELLED},
    Order.Status.SHIPPED: {Order.Status.DELIVERED},
    Order.Status.DELIVERED: set(),
    Order.Status.CANCELLED: set(),
}


def can_transition_order_status(current_status: str, target_status: str) -> bool:
    """Return True if moving an order from current_status to target_status is allowed."""
    if current_status == target_status:
        return True
    allowed = ALLOWED_ORDER_STATUS_TRANSITIONS.get(current_status, set())
    return target_status in allowed


def get_allowed_next_statuses(current_status: str) -> list[tuple[str, str]]:
    """Return list of (value, label) tuples for valid next order statuses."""
    allowed_set = ALLOWED_ORDER_STATUS_TRANSITIONS.get(current_status, set())
    return [
        (choice.value, choice.label)
        for choice in Order.Status
        if choice.value in allowed_set
    ]


def transition_order_status(order: Order, target_status: str) -> tuple[bool, str]:
    """Validate and apply an order status change, restoring stock once if cancelled."""
    if target_status not in Order.Status.values:
        return False, 'Invalid order status selected.'

    if order.status == target_status:
        return True, f'Order {order.order_number} is already {order.get_status_display()}.'

    if not can_transition_order_status(order.status, target_status):
        target_label = Order.Status(target_status).label
        return False, (
            f'Invalid status transition for {order.order_number}: '
            f'cannot move from {order.get_status_display()} to {target_label}.'
        )

    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        if not can_transition_order_status(locked_order.status, target_status):
            target_label = Order.Status(target_status).label
            return False, (
                f'Invalid status transition for {locked_order.order_number}: '
                f'cannot move from {locked_order.get_status_display()} to {target_label}.'
            )

        previous_status = locked_order.status
        locked_order.status = target_status
        locked_order.save(update_fields=['status', 'updated_at'])

        if target_status == Order.Status.CANCELLED and previous_status != Order.Status.CANCELLED:
            for item in locked_order.items.select_related('product'):
                Product.objects.filter(pk=item.product_id).update(stock=F('stock') + item.quantity)

        order.status = locked_order.status

    return True, f'Order {order.order_number} updated to {order.get_status_display()}.'
