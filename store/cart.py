from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404

from .models import Cart, CartItem, Product

GUEST_CART_SESSION_KEY = 'shop_sphere_guest_cart_id'
FREE_SHIPPING_THRESHOLD = Decimal('750.00')
FLAT_SHIPPING_FEE = Decimal('49.00')


def get_cart(request, create: bool = False):
    """Return the active Cart for an authenticated user or guest session."""
    if request.user.is_authenticated:
        if create:
            cart, _ = Cart.objects.get_or_create(user=request.user)
            return cart
        return Cart.objects.filter(user=request.user).first()

    guest_cart_id = request.session.get(GUEST_CART_SESSION_KEY)
    if guest_cart_id:
        cart = Cart.objects.filter(pk=guest_cart_id, user__isnull=True).first()
        if cart is not None:
            return cart

    session_key = request.session.session_key
    if not session_key:
        if not create:
            return None
        request.session.create()
        session_key = request.session.session_key

    if create:
        cart, _ = Cart.objects.get_or_create(session_key=session_key, defaults={'user': None})
        request.session[GUEST_CART_SESSION_KEY] = cart.id
        return cart

    return Cart.objects.filter(session_key=session_key, user__isnull=True).first()


def merge_guest_cart_into_user(request, user) -> None:
    """Merge any items from a guest session cart into the authenticated user's cart."""
    if request is None or not getattr(user, 'is_authenticated', False):
        return

    guest_cart_id = request.session.pop(GUEST_CART_SESSION_KEY, None)
    if not guest_cart_id:
        return

    guest_cart = (
        Cart.objects.filter(pk=guest_cart_id, user__isnull=True)
        .prefetch_related('items__product__category')
        .first()
    )
    if guest_cart is None:
        return

    with transaction.atomic():
        user_cart, _ = Cart.objects.get_or_create(user=user)
        for guest_item in guest_cart.items.all():
            product = guest_item.product
            if not product.is_active or not product.category.is_active or product.stock <= 0:
                continue

            existing_item = CartItem.objects.filter(cart=user_cart, product=product).first()
            if existing_item:
                combined_qty = min(existing_item.quantity + guest_item.quantity, product.stock)
                if combined_qty != existing_item.quantity:
                    existing_item.quantity = combined_qty
                    existing_item.save(update_fields=['quantity', 'updated_at'])
            else:
                CartItem.objects.create(
                    cart=user_cart,
                    product=product,
                    quantity=min(guest_item.quantity, product.stock),
                )
        guest_cart.delete()


def add_product_to_cart(request, product: Product, quantity: int = 1) -> tuple[bool, str]:
    """Add quantity of product to the current cart while enforcing stock limits."""
    if not product.is_active or not product.category.is_active:
        return False, 'This product is currently unavailable.'
    if product.stock <= 0:
        return False, f'"{product.name}" is currently out of stock.'
    if quantity < 1:
        return False, 'Quantity must be at least 1.'

    with transaction.atomic():
        cart = get_cart(request, create=True)
        item = CartItem.objects.filter(cart=cart, product=product).first()
        current_qty = item.quantity if item else 0
        target_qty = current_qty + quantity

        if target_qty > product.stock:
            if current_qty >= product.stock:
                return False, f'You already have the maximum available stock ({product.stock}) of "{product.name}" in your cart.'
            return False, f'Only {product.stock} unit(s) of "{product.name}" available in stock.'

        if item:
            item.quantity = target_qty
            item.save(update_fields=['quantity', 'updated_at'])
        else:
            CartItem.objects.create(cart=cart, product=product, quantity=quantity)

    return True, f'Added {quantity} × "{product.name}" to your cart.'


def update_cart_item_quantity(cart: Cart, item_id: int, quantity: int) -> tuple[bool, str]:
    """Update a CartItem quantity (or remove if <= 0) scoped to the given cart."""
    item = get_object_or_404(CartItem.objects.select_related('product', 'product__category'), pk=item_id, cart=cart)
    product = item.product

    if quantity <= 0:
        name = product.name
        item.delete()
        return True, f'Removed "{name}" from your cart.'

    if not product.is_active or not product.category.is_active:
        return False, f'"{product.name}" is no longer available.'

    if quantity > product.stock:
        return False, f'Only {product.stock} unit(s) of "{product.name}" available in stock.'

    item.quantity = quantity
    item.save(update_fields=['quantity', 'updated_at'])
    return True, f'Updated "{product.name}" quantity to {quantity}.'


def remove_cart_item(cart: Cart, item_id: int) -> str:
    """Delete a CartItem scoped strictly to the given cart."""
    item = get_object_or_404(CartItem.objects.select_related('product'), pk=item_id, cart=cart)
    name = item.product.name
    item.delete()
    return f'Removed "{name}" from your cart.'


def get_cart_summary(cart) -> dict:
    """Compute cart items, subtotal, shipping estimate, and free-shipping progress."""
    if cart is None:
        return {
            'items': [],
            'item_count': 0,
            'subtotal': Decimal('0.00'),
            'shipping_cost': Decimal('0.00'),
            'free_shipping_threshold': FREE_SHIPPING_THRESHOLD,
            'amount_to_free_shipping': FREE_SHIPPING_THRESHOLD,
            'estimated_total': Decimal('0.00'),
            'has_stock_issues': False,
        }

    items = list(cart.items.select_related('product', 'product__category').order_by('-added_at'))
    item_count = sum(item.quantity for item in items)
    subtotal = sum((item.line_total for item in items), Decimal('0.00'))

    if subtotal == Decimal('0.00') or subtotal >= FREE_SHIPPING_THRESHOLD:
        shipping_cost = Decimal('0.00')
        amount_to_free_shipping = Decimal('0.00')
    else:
        shipping_cost = FLAT_SHIPPING_FEE
        amount_to_free_shipping = FREE_SHIPPING_THRESHOLD - subtotal

    has_stock_issues = any(
        (not item.product.is_active)
        or (not item.product.category.is_active)
        or (item.product.stock < item.quantity)
        for item in items
    )

    return {
        'items': items,
        'item_count': item_count,
        'subtotal': subtotal,
        'shipping_cost': shipping_cost,
        'free_shipping_threshold': FREE_SHIPPING_THRESHOLD,
        'amount_to_free_shipping': amount_to_free_shipping,
        'estimated_total': subtotal + shipping_cost,
        'has_stock_issues': has_stock_issues,
    }
