from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from .cart import merge_guest_cart_into_user


@receiver(user_logged_in)
def handle_user_logged_in(sender, request, user, **kwargs):
    """Merge any guest session cart items into the user's cart upon login or registration."""
    merge_guest_cart_into_user(request, user)
