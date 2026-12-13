from decimal import Decimal, InvalidOperation
import uuid

from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .cart import (
    add_product_to_cart,
    get_cart,
    get_cart_summary,
    remove_cart_item,
    update_cart_item_quantity,
)
from .forms import CustomerLoginForm, CustomerRegistrationForm, ShippingAddressForm
from .models import Category, Order, Product, ShippingAddress, Wishlist, WishlistItem
from .orders import OrderPlacementError, place_cod_order


def home_view(request):
    """Render the ShopSphere homepage with categories, featured, and latest products."""
    categories = (
        Category.objects.filter(is_active=True)
        .annotate(product_count=Count('products', filter=Q(products__is_active=True)))
        .order_by('name')[:6]
    )
    active_products = Product.objects.filter(is_active=True, category__is_active=True).select_related('category')
    featured_products = active_products.filter(is_featured=True).order_by('-created_at')[:8]
    latest_products = active_products.order_by('-created_at')[:8]

    context = {
        'categories': categories,
        'featured_products': featured_products,
        'latest_products': latest_products,
        'total_active_products': active_products.count(),
        'total_active_categories': Category.objects.filter(is_active=True).count(),
    }
    return render(request, 'store/home.html', context)


def category_list_view(request):
    """Display all active storefront categories with product counts."""
    categories = (
        Category.objects.filter(is_active=True)
        .annotate(product_count=Count('products', filter=Q(products__is_active=True)))
        .order_by('name')
    )
    return render(request, 'store/category_list.html', {'categories': categories})


def product_list_view(request):
    """Display the filterable, searchable, sortable, and paginated product catalog."""
    products = Product.objects.filter(is_active=True, category__is_active=True).select_related('category')
    categories = list(
        Category.objects.filter(is_active=True)
        .annotate(product_count=Count('products', filter=Q(products__is_active=True)))
        .order_by('name')
    )

    query = request.GET.get('q', '').strip()
    category_slug = request.GET.get('category', '').strip()
    min_price_raw = request.GET.get('min_price', '').strip()
    max_price_raw = request.GET.get('max_price', '').strip()
    sort_raw = request.GET.get('sort', '').strip()
    sort_option = sort_raw or 'newest'

    filter_errors = []
    selected_category = None

    if query:
        products = products.filter(
            Q(name__icontains=query)
            | Q(short_description__icontains=query)
            | Q(description__icontains=query)
            | Q(sku__icontains=query)
            | Q(category__name__icontains=query)
        )

    if category_slug:
        selected_category = next((cat for cat in categories if cat.slug == category_slug), None)
        if selected_category is None:
            selected_category = Category.objects.filter(slug=category_slug, is_active=True).first()
        if selected_category:
            products = products.filter(category=selected_category)
        else:
            products = products.none()
            filter_errors.append('The selected category does not exist or is currently unavailable.')

    min_price = None
    max_price = None
    if min_price_raw:
        try:
            parsed_min = Decimal(min_price_raw)
            if not parsed_min.is_finite():
                filter_errors.append('Minimum price must be a finite number.')
            elif parsed_min < 0:
                filter_errors.append('Minimum price cannot be negative.')
            else:
                min_price = parsed_min
        except InvalidOperation:
            filter_errors.append('Minimum price must be a valid number.')

    if max_price_raw:
        try:
            parsed_max = Decimal(max_price_raw)
            if not parsed_max.is_finite():
                filter_errors.append('Maximum price must be a finite number.')
            elif parsed_max < 0:
                filter_errors.append('Maximum price cannot be negative.')
            else:
                max_price = parsed_max
        except InvalidOperation:
            filter_errors.append('Maximum price must be a valid number.')

    if min_price is not None and max_price is not None and min_price > max_price:
        filter_errors.append('Minimum price cannot exceed maximum price.')
    else:
        if min_price is not None:
            products = products.filter(price__gte=min_price)
        if max_price is not None:
            products = products.filter(price__lte=max_price)

    sort_labels = {
        'newest': 'Newest First',
        'price_asc': 'Price: Low to High',
        'price_desc': 'Price: High to Low',
        'rating': 'Highest Rated',
    }
    sort_mapping = {
        'newest': ('-created_at',),
        'price_asc': ('price', '-created_at'),
        'price_desc': ('-price', '-created_at'),
        'rating': ('-rating', '-review_count', '-created_at'),
    }
    if sort_option not in sort_mapping:
        filter_errors.append('Unsupported sort option selected; showing newest products instead.')
        sort_option = 'newest'
    products = products.order_by(*sort_mapping[sort_option])

    paginator = Paginator(products, 12)
    page_obj = paginator.get_page(request.GET.get('page'))

    active_filter_count = sum(
        bool(item) for item in (query, selected_category, min_price is not None, max_price is not None, sort_option != 'newest')
    )

    context = {
        'page_obj': page_obj,
        'products': page_obj.object_list,
        'categories': categories,
        'selected_category': selected_category,
        'query': query,
        'category_slug': category_slug,
        'min_price': min_price_raw,
        'max_price': max_price_raw,
        'sort_option': sort_option,
        'sort_label': sort_labels[sort_option],
        'filter_errors': filter_errors,
        'total_results': paginator.count,
        'active_filter_count': active_filter_count,
        'has_active_filters': any([query, category_slug, min_price_raw, max_price_raw, sort_option != 'newest']),
    }
    return render(request, 'store/product_list.html', context)


def product_detail_view(request, slug):
    """Display full product details, pricing, rating, stock status, and related items."""
    product = get_object_or_404(
        Product.objects.select_related('category'),
        slug=slug,
        is_active=True,
        category__is_active=True,
    )
    related_products = (
        Product.objects.filter(category=product.category, category__is_active=True, is_active=True)
        .exclude(pk=product.pk)
        .select_related('category')
        .order_by('-is_featured', '-created_at')[:4]
    )
    context = {
        'product': product,
        'related_products': related_products,
    }
    return render(request, 'store/product_detail.html', context)


def register_view(request):
    """Register a new customer account using Django password hashing and validation."""
    if request.user.is_authenticated:
        return redirect('store:account')

    if request.method == 'POST':
        form = CustomerRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            auth_login(request, user)
            display_name = user.first_name or user.username
            messages.success(request, f'Welcome to ShopSphere, {display_name}! Your account has been created.')
            return redirect('store:home')
    else:
        form = CustomerRegistrationForm()

    return render(request, 'store/auth/register.html', {'form': form})


class CustomerLoginView(LoginView):
    """Authenticate an existing customer and respect Django's safe next redirect."""

    template_name = 'store/auth/login.html'
    authentication_form = CustomerLoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        user = form.get_user()
        display_name = user.first_name or user.username
        messages.success(self.request, f'Welcome back, {display_name}!')
        return super().form_valid(form)


class CustomerLogoutView(LogoutView):
    """Sign out the current user via POST and redirect to the homepage."""

    next_page = 'store:home'

    def post(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            messages.info(request, 'You have been signed out safely.')
        return super().post(request, *args, **kwargs)


@login_required
def account_view(request):
    """Display the authenticated customer's account overview and navigation."""
    return render(request, 'store/account.html', {'account_user': request.user})


def _safe_next_url(request, fallback_url: str) -> str:
    """Return a safe local redirect target from POST/GET next parameter or fallback."""
    candidate = request.POST.get('next') or request.GET.get('next') or ''
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return fallback_url


def cart_detail_view(request):
    """Display the current customer or guest shopping cart and order summary."""
    cart = get_cart(request, create=False)
    summary = get_cart_summary(cart)
    return render(request, 'store/cart.html', summary)


@require_POST
def cart_add_view(request, slug):
    """Add an active product to the shopping cart with stock and quantity validation."""
    product = get_object_or_404(
        Product.objects.select_related('category'),
        slug=slug,
        is_active=True,
        category__is_active=True,
    )
    fallback = reverse('store:product_detail', kwargs={'slug': product.slug})
    raw_qty = request.POST.get('quantity', '1').strip()
    try:
        quantity = int(raw_qty)
    except (TypeError, ValueError):
        messages.error(request, 'Please enter a valid whole-number quantity.')
        return redirect(_safe_next_url(request, fallback))

    success, feedback = add_product_to_cart(request, product, quantity)
    if success:
        messages.success(request, feedback)
    else:
        messages.error(request, feedback)

    return redirect(_safe_next_url(request, fallback))


@require_POST
def cart_update_view(request, item_id):
    """Update the quantity of an item in the current cart."""
    cart = get_cart(request, create=False)
    if cart is None:
        messages.error(request, 'Your shopping cart is empty.')
        return redirect('store:cart_detail')

    raw_qty = request.POST.get('quantity', '').strip()
    try:
        quantity = int(raw_qty)
    except (TypeError, ValueError):
        messages.error(request, 'Quantity must be a valid whole number.')
        return redirect('store:cart_detail')

    success, feedback = update_cart_item_quantity(cart, item_id, quantity)
    if success:
        messages.success(request, feedback)
    else:
        messages.error(request, feedback)
    return redirect('store:cart_detail')


@require_POST
def cart_remove_view(request, item_id):
    """Remove a line item from the current shopping cart."""
    cart = get_cart(request, create=False)
    if cart is None:
        messages.info(request, 'Your shopping cart is already empty.')
        return redirect('store:cart_detail')

    feedback = remove_cart_item(cart, item_id)
    messages.info(request, feedback)
    return redirect('store:cart_detail')


@login_required
def wishlist_detail_view(request):
    """Display products saved in the authenticated customer's wishlist."""
    wishlist, _ = Wishlist.objects.get_or_create(user=request.user)
    items = list(
        wishlist.items.select_related('product', 'product__category')
        .filter(product__is_active=True, product__category__is_active=True)
        .order_by('-added_at')
    )
    return render(request, 'store/wishlist.html', {'wishlist': wishlist, 'wishlist_items': items})


@login_required
@require_POST
def wishlist_toggle_view(request, slug):
    """Add or remove a product from the authenticated customer's wishlist."""
    product = get_object_or_404(
        Product.objects.select_related('category'),
        slug=slug,
        is_active=True,
        category__is_active=True,
    )
    wishlist, _ = Wishlist.objects.get_or_create(user=request.user)
    existing = WishlistItem.objects.filter(wishlist=wishlist, product=product).first()
    if existing:
        existing.delete()
        messages.info(request, f'Removed "{product.name}" from your wishlist.')
    else:
        WishlistItem.objects.create(wishlist=wishlist, product=product)
        messages.success(request, f'Saved "{product.name}" to your wishlist.')

    fallback = reverse('store:product_detail', kwargs={'slug': product.slug})
    return redirect(_safe_next_url(request, fallback))


@login_required
@require_POST
def wishlist_remove_view(request, item_id):
    """Remove an item directly from the authenticated user's wishlist."""
    item = get_object_or_404(
        WishlistItem.objects.select_related('product'),
        pk=item_id,
        wishlist__user=request.user,
    )
    name = item.product.name
    item.delete()
    messages.info(request, f'Removed "{name}" from your wishlist.')
    return redirect('store:wishlist_detail')


@login_required
@require_POST
def wishlist_move_to_cart_view(request, item_id):
    """Move a saved wishlist item into the shopping cart."""
    item = get_object_or_404(
        WishlistItem.objects.select_related('product', 'product__category'),
        pk=item_id,
        wishlist__user=request.user,
    )
    success, feedback = add_product_to_cart(request, item.product, 1)
    if success:
        item.delete()
        messages.success(request, f'Moved "{item.product.name}" to your cart.')
        return redirect('store:cart_detail')

    messages.error(request, feedback)
    return redirect('store:wishlist_detail')


@login_required
def address_list_view(request):
    """Display and manage the authenticated customer's saved shipping addresses."""
    addresses = list(request.user.shipping_addresses.all())
    return render(request, 'store/addresses/address_list.html', {'addresses': addresses})


@login_required
def address_create_view(request):
    """Create a new shipping address owned by the authenticated customer."""
    has_existing = request.user.shipping_addresses.exists()
    if request.method == 'POST':
        form = ShippingAddressForm(request.POST)
        if form.is_valid():
            address = form.save(commit=False)
            address.user = request.user
            if not has_existing:
                address.is_default = True
            address.save()
            messages.success(request, 'Shipping address added successfully.')
            return redirect(_safe_next_url(request, reverse('store:address_list')))
    else:
        form = ShippingAddressForm(initial={'is_default': not has_existing})

    return render(
        request,
        'store/addresses/address_form.html',
        {
            'form': form,
            'page_title': 'Add Shipping Address',
            'submit_label': 'Save Address',
            'next_url': _safe_next_url(request, ''),
        },
    )


@login_required
def address_edit_view(request, pk):
    """Edit an existing shipping address owned by the authenticated customer."""
    address = get_object_or_404(ShippingAddress, pk=pk, user=request.user)
    if request.method == 'POST':
        form = ShippingAddressForm(request.POST, instance=address)
        if form.is_valid():
            form.save()
            messages.success(request, 'Shipping address updated.')
            return redirect(_safe_next_url(request, reverse('store:address_list')))
    else:
        form = ShippingAddressForm(instance=address)

    return render(
        request,
        'store/addresses/address_form.html',
        {
            'form': form,
            'address': address,
            'page_title': 'Edit Shipping Address',
            'submit_label': 'Update Address',
            'next_url': _safe_next_url(request, ''),
        },
    )


@login_required
@require_POST
def address_delete_view(request, pk):
    """Delete a shipping address owned by the authenticated customer."""
    address = get_object_or_404(ShippingAddress, pk=pk, user=request.user)
    was_default = address.is_default
    address.delete()
    if was_default:
        replacement = request.user.shipping_addresses.first()
        if replacement:
            replacement.is_default = True
            replacement.save(update_fields=['is_default', 'updated_at'])
    messages.info(request, 'Shipping address deleted.')
    return redirect('store:address_list')


@login_required
@require_POST
def address_set_default_view(request, pk):
    """Set one of the customer's shipping addresses as their default address."""
    address = get_object_or_404(ShippingAddress, pk=pk, user=request.user)
    address.is_default = True
    address.save()
    messages.success(request, f'"{address.address_line_1}" is now your default shipping address.')
    return redirect(_safe_next_url(request, reverse('store:address_list')))


@login_required
def checkout_view(request):
    """Review cart, select or add a shipping address, and place a Cash on Delivery order."""
    cart = get_cart(request, create=False)
    summary = get_cart_summary(cart)
    addresses = list(request.user.shipping_addresses.all())
    default_address = next((addr for addr in addresses if addr.is_default), addresses[0] if addresses else None)

    if request.method == 'POST':
        submitted_token = request.POST.get('checkout_token', '').strip()
        session_token = request.session.get('checkout_submission_token')

        if not session_token or not submitted_token or submitted_token != session_token:
            last_order_number = request.session.get('last_placed_order_number')
            if last_order_number and not summary['items']:
                messages.info(
                    request,
                    f'Order {last_order_number} was already placed. Duplicate submission was prevented.',
                )
                return redirect('store:order_confirmation', order_number=last_order_number)
            messages.warning(
                request,
                'Your checkout session expired or was already submitted. Please review your cart and try again.',
            )
            return redirect('store:checkout' if summary['items'] else 'store:cart_detail')

        if not summary['items']:
            messages.info(request, 'Your shopping cart is empty. Add items before checking out.')
            return redirect('store:cart_detail')

        address_choice = request.POST.get('address_choice', '').strip()
        payment_method = request.POST.get('payment_method', Order.PaymentMethod.COD).strip()
        notes = request.POST.get('notes', '')

        if not address_choice and not addresses:
            address_choice = 'new'

        address_form = ShippingAddressForm(
            request.POST if address_choice == 'new' else None,
            initial={'is_default': not addresses},
        )
        selected_address = None
        checkout_error = None

        if payment_method != Order.PaymentMethod.COD:
            checkout_error = 'Only Cash on Delivery (COD) is currently supported.'
        elif address_choice == 'new':
            if address_form.is_valid():
                try:
                    with transaction.atomic():
                        new_addr = address_form.save(commit=False)
                        new_addr.user = request.user
                        if not addresses:
                            new_addr.is_default = True
                        new_addr.save()
                        order = place_cod_order(
                            user=request.user,
                            cart=cart,
                            shipping_address=new_addr,
                            notes=notes,
                        )
                except OrderPlacementError as exc:
                    checkout_error = str(exc)
                else:
                    request.session.pop('checkout_submission_token', None)
                    request.session['last_placed_order_number'] = order.order_number
                    messages.success(request, f'Order {order.order_number} placed successfully!')
                    return redirect('store:order_confirmation', order_number=order.order_number)
            else:
                checkout_error = 'Please correct the errors in the new shipping address form.'
        else:
            if address_choice.isdigit():
                selected_address = ShippingAddress.objects.filter(
                    pk=int(address_choice),
                    user=request.user,
                ).first()

            if selected_address is None:
                checkout_error = 'Please select a valid shipping address or add a new one.'
            else:
                try:
                    order = place_cod_order(
                        user=request.user,
                        cart=cart,
                        shipping_address=selected_address,
                        notes=notes,
                    )
                except OrderPlacementError as exc:
                    checkout_error = str(exc)
                else:
                    request.session.pop('checkout_submission_token', None)
                    request.session['last_placed_order_number'] = order.order_number
                    messages.success(request, f'Order {order.order_number} placed successfully!')
                    return redirect('store:order_confirmation', order_number=order.order_number)

        if checkout_error:
            messages.error(request, checkout_error)

        context = {
            **summary,
            'addresses': addresses,
            'selected_choice': address_choice or ('new' if not addresses else str(default_address.id)),
            'address_form': address_form,
            'notes': notes,
            'checkout_token': session_token,
            'payment_method_label': Order.PaymentMethod.COD.label,
        }
        return render(request, 'store/checkout.html', context)

    # GET /checkout/
    if not summary['items']:
        messages.info(request, 'Your shopping cart is empty. Add items before checking out.')
        return redirect('store:cart_detail')

    checkout_token = uuid.uuid4().hex
    request.session['checkout_submission_token'] = checkout_token
    address_form = ShippingAddressForm(initial={'is_default': not addresses})

    context = {
        **summary,
        'addresses': addresses,
        'selected_choice': str(default_address.id) if default_address else 'new',
        'address_form': address_form,
        'notes': '',
        'checkout_token': checkout_token,
        'payment_method_label': Order.PaymentMethod.COD.label,
    }
    return render(request, 'store/checkout.html', context)


@login_required
def order_confirmation_view(request, order_number):
    """Display confirmation summary for a newly placed customer order."""
    order = get_object_or_404(
        Order.objects.prefetch_related('items__product'),
        order_number=order_number,
        user=request.user,
    )
    return render(request, 'store/orders/order_confirmation.html', {'order': order})


@login_required
def order_list_view(request):
    """Display the authenticated customer's order history."""
    orders = list(
        Order.objects.filter(user=request.user)
        .prefetch_related('items')
        .order_by('-created_at')
    )
    return render(request, 'store/orders/order_list.html', {'orders': orders})


@login_required
def order_detail_view(request, order_number):
    """Display detailed order breakdown and status tracking for the owning customer."""
    order = get_object_or_404(
        Order.objects.prefetch_related('items__product'),
        order_number=order_number,
        user=request.user,
    )
    return render(request, 'store/orders/order_detail.html', {'order': order})
