from django.db.models import Sum

from .cart import GUEST_CART_SESSION_KEY
from .models import CartItem, Category, WishlistItem


def store_navigation(request):
    """Provide active categories plus live cart & wishlist counts using minimal queries."""
    if request.user.is_authenticated:
        cart_item_count = (
            CartItem.objects.filter(cart__user=request.user).aggregate(total=Sum('quantity'))['total']
            or 0
        )
        wishlist_product_ids = set(
            WishlistItem.objects.filter(
                wishlist__user=request.user,
                product__is_active=True,
                product__category__is_active=True,
            ).values_list('product_id', flat=True)
        )
    else:
        cart_item_count = 0
        guest_cart_id = request.session.get(GUEST_CART_SESSION_KEY)
        if guest_cart_id:
            cart_item_count = (
                CartItem.objects.filter(
                    cart_id=guest_cart_id,
                    cart__user__isnull=True,
                ).aggregate(total=Sum('quantity'))['total']
                or 0
            )
        elif request.session.session_key:
            cart_item_count = (
                CartItem.objects.filter(
                    cart__session_key=request.session.session_key,
                    cart__user__isnull=True,
                ).aggregate(total=Sum('quantity'))['total']
                or 0
            )
        wishlist_product_ids = set()

    return {
        'nav_categories': Category.objects.filter(is_active=True).order_by('name')[:8],
        'cart_item_count': cart_item_count,
        'wishlist_item_count': len(wishlist_product_ids),
        'wishlist_product_ids': wishlist_product_ids,
    }
