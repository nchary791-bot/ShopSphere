from decimal import Decimal
from pathlib import Path
import tempfile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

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

User = get_user_model()


class ProjectConfigurationTests(SimpleTestCase):
    """Verify Phase 1 project settings and directory configuration."""

    def test_store_app_is_installed(self):
        self.assertIn('store.apps.StoreConfig', settings.INSTALLED_APPS)

    def test_template_and_static_media_directories_configured(self):
        self.assertIn(settings.BASE_DIR / 'templates', settings.TEMPLATES[0]['DIRS'])
        self.assertIn(settings.BASE_DIR / 'static', settings.STATICFILES_DIRS)
        self.assertEqual(settings.MEDIA_ROOT, settings.BASE_DIR / 'media')
        self.assertEqual(settings.MEDIA_URL, '/media/')

    def test_secret_key_and_allowed_hosts_are_set(self):
        self.assertTrue(settings.SECRET_KEY)
        self.assertIn('127.0.0.1', settings.ALLOWED_HOSTS)
        self.assertIn('localhost', settings.ALLOWED_HOSTS)

    def test_directories_exist_on_disk(self):
        for rel_path in ('templates', 'static/css', 'static/js', 'static/images', 'media'):
            self.assertTrue((settings.BASE_DIR / rel_path).is_dir(), f'Missing directory: {rel_path}')


class CategoryAndProductModelTests(TestCase):
    """Verify Category and Product creation, slug uniqueness, properties, and constraints."""

    def setUp(self):
        self.category = Category.objects.create(name='Electronics')

    def test_category_auto_generates_slug(self):
        self.assertEqual(self.category.slug, 'electronics')
        self.assertEqual(str(self.category), 'Electronics')

    def test_product_auto_generates_unique_slugs_and_properties(self):
        p1 = Product.objects.create(
            category=self.category,
            name='Wireless Headphones',
            description='Noise cancelling over-ear headphones.',
            price=Decimal('99.99'),
            compare_at_price=Decimal('129.99'),
            stock=12,
            rating=Decimal('4.50'),
        )
        p2 = Product.objects.create(
            category=self.category,
            name='Wireless Headphones',
            description='Second edition.',
            price=Decimal('109.99'),
            stock=0,
        )
        self.assertEqual(p1.slug, 'wireless-headphones')
        self.assertEqual(p2.slug, 'wireless-headphones-1')
        self.assertTrue(p1.is_in_stock)
        self.assertFalse(p2.is_in_stock)
        self.assertEqual(p1.discount_percentage, 23)
        self.assertEqual(p2.discount_percentage, 0)

    def test_product_price_must_be_positive(self):
        product = Product(
            category=self.category,
            name='Free Invalid Item',
            description='Invalid price test.',
            price=Decimal('0.00'),
        )
        with self.assertRaises(ValidationError):
            product.full_clean()
        with self.assertRaises(IntegrityError):
            product.save()

    def test_product_compare_at_price_must_exceed_price(self):
        product = Product(
            category=self.category,
            name='Bad Compare Price',
            description='Compare price test.',
            price=Decimal('50.00'),
            compare_at_price=Decimal('40.00'),
        )
        with self.assertRaises(ValidationError):
            product.full_clean()

    def test_product_rating_cannot_exceed_five(self):
        product = Product(
            category=self.category,
            name='Overrated Product',
            description='Rating test.',
            price=Decimal('19.99'),
            rating=Decimal('5.50'),
        )
        with self.assertRaises(ValidationError):
            product.full_clean()


class CartAndWishlistModelTests(TestCase):
    """Verify Cart, CartItem, Wishlist, and WishlistItem relationships and constraints."""

    def setUp(self):
        self.user = User.objects.create_user(username='alice', password='Password123!')
        self.category = Category.objects.create(name='Accessories')
        self.product = Product.objects.create(
            category=self.category,
            name='Mechanical Keyboard',
            description='Tactile RGB keyboard.',
            price=Decimal('75.00'),
            stock=5,
        )

    def test_cart_calculations_and_unique_product_constraint(self):
        cart = Cart.objects.create(user=self.user)
        item = CartItem.objects.create(cart=cart, product=self.product, quantity=2)
        self.assertEqual(item.line_total, Decimal('150.00'))
        self.assertEqual(cart.total_items, 2)
        self.assertEqual(cart.subtotal, Decimal('150.00'))
        self.assertIn(self.product, cart.products.all())

        with self.assertRaises(IntegrityError):
            CartItem.objects.create(cart=cart, product=self.product, quantity=1)

    def test_cart_item_stock_validation(self):
        cart = Cart.objects.create(user=self.user)
        oversized_item = CartItem(cart=cart, product=self.product, quantity=10)
        with self.assertRaises(ValidationError):
            oversized_item.full_clean()

    def test_cart_requires_user_or_session_key(self):
        empty_cart = Cart()
        with self.assertRaises(ValidationError):
            empty_cart.full_clean()
        with self.assertRaises(IntegrityError):
            empty_cart.save()

    def test_wishlist_many_to_many_and_uniqueness(self):
        wishlist = Wishlist.objects.create(user=self.user)
        WishlistItem.objects.create(wishlist=wishlist, product=self.product)
        self.assertEqual(wishlist.products.count(), 1)
        self.assertIn(self.product, wishlist.products.all())

        with self.assertRaises(IntegrityError):
            WishlistItem.objects.create(wishlist=wishlist, product=self.product)


class ShippingAddressAndOrderModelTests(TestCase):
    """Verify ShippingAddress default switching and Order/OrderItem creation."""

    def setUp(self):
        self.user = User.objects.create_user(username='bob', password='Password123!')
        self.category = Category.objects.create(name='Home')
        self.product = Product.objects.create(
            category=self.category,
            name='Desk Lamp',
            description='LED desk lamp.',
            price=Decimal('45.00'),
            stock=8,
        )

    def test_only_one_default_shipping_address_per_user(self):
        addr1 = ShippingAddress.objects.create(
            user=self.user,
            full_name='Bob Builder',
            phone='+15551234567',
            address_line_1='101 Main St',
            city='Austin',
            state='TX',
            postal_code='78701',
            country='USA',
            is_default=True,
        )
        addr2 = ShippingAddress.objects.create(
            user=self.user,
            full_name='Bob Builder',
            phone='+15551234567',
            address_line_1='202 Oak Ave',
            city='Austin',
            state='TX',
            postal_code='78702',
            country='USA',
            is_default=True,
        )
        addr1.refresh_from_db()
        self.assertFalse(addr1.is_default)
        self.assertTrue(addr2.is_default)

    def test_order_generates_number_and_calculates_item_totals(self):
        address = ShippingAddress.objects.create(
            user=self.user,
            full_name='Bob Builder',
            phone='+15551234567',
            address_line_1='101 Main St',
            city='Austin',
            state='TX',
            postal_code='78701',
            country='USA',
            is_default=True,
        )
        order = Order.objects.create(
            user=self.user,
            shipping_address=address,
            shipping_full_name=address.full_name,
            shipping_phone=address.phone,
            shipping_address_line_1=address.address_line_1,
            shipping_city=address.city,
            shipping_state=address.state,
            shipping_postal_code=address.postal_code,
            shipping_country=address.country,
            subtotal=Decimal('90.00'),
            shipping_cost=Decimal('5.00'),
            total_amount=Decimal('95.00'),
        )
        order_item = OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            unit_price=self.product.price,
            quantity=2,
        )
        self.assertTrue(order.order_number.startswith('SS-'))
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(order_item.line_total, Decimal('90.00'))


class StorefrontViewTests(TestCase):
    """Verify Phase 3 homepage, navigation, product catalog, filtering, pagination, and detail views."""

    def setUp(self):
        self.electronics = Category.objects.create(
            name='Electronics',
            description='Audio, gadgets, and smart accessories.',
        )
        self.home_cat = Category.objects.create(
            name='Home & Living',
            description='Lighting and desk essentials.',
        )
        self.inactive_cat = Category.objects.create(
            name='Archived',
            is_active=False,
        )

        self.headphones = Product.objects.create(
            category=self.electronics,
            name='Studio Wireless Headphones',
            sku='ELEC-001',
            short_description='Active noise cancellation.',
            description='High-fidelity over-ear wireless headphones with 30h battery.',
            price=Decimal('149.99'),
            compare_at_price=Decimal('199.99'),
            stock=15,
            rating=Decimal('4.70'),
            review_count=42,
            is_featured=True,
        )
        self.lamp = Product.objects.create(
            category=self.home_cat,
            name='Minimalist LED Desk Lamp',
            sku='HOME-001',
            description='Warm-to-cool dimmable aluminum desk lamp.',
            price=Decimal('39.50'),
            stock=0,
            rating=Decimal('4.20'),
            review_count=10,
            is_featured=False,
        )
        self.hidden_product = Product.objects.create(
            category=self.electronics,
            name='Hidden Prototype',
            description='Should never appear in storefront.',
            price=Decimal('999.00'),
            stock=5,
            is_active=False,
        )

    def test_homepage_renders_categories_featured_and_latest_products(self):
        response = self.client.get(reverse('store:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'ShopSphere')
        self.assertContains(response, self.headphones.name)
        self.assertContains(response, self.lamp.name)
        self.assertNotContains(response, self.hidden_product.name)
        self.assertNotContains(response, self.inactive_cat.name)

    def test_navigation_routes_render_successfully(self):
        for url_name in ('store:home', 'store:product_list', 'store:category_list', 'store:login', 'store:cart_detail'):
            response = self.client.get(reverse(url_name))
            self.assertEqual(response.status_code, 200, f'Failed on route: {url_name}')

        wishlist_url = reverse('store:wishlist_detail')
        res_anon = self.client.get(wishlist_url)
        self.assertRedirects(res_anon, f"{reverse('store:login')}?next={wishlist_url}")

        user = User.objects.create_user(username='navtester', password='Password123!')
        self.client.force_login(user)
        res_auth = self.client.get(wishlist_url)
        self.assertEqual(res_auth.status_code, 200)

    def test_category_list_excludes_inactive_categories(self):
        response = self.client.get(reverse('store:category_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Electronics')
        self.assertContains(response, 'Home &amp; Living')
        self.assertNotContains(response, 'Archived')

    def test_product_list_search_category_price_and_sort(self):
        url = reverse('store:product_list')

        # Search by keyword
        res_search = self.client.get(url, {'q': 'Headphones'})
        self.assertContains(res_search, self.headphones.name)
        self.assertNotContains(res_search, self.lamp.name)

        # Filter by category
        res_cat = self.client.get(url, {'category': self.home_cat.slug})
        self.assertContains(res_cat, self.lamp.name)
        self.assertNotContains(res_cat, self.headphones.name)

        # Filter by price range
        res_price = self.client.get(url, {'min_price': '50', 'max_price': '200'})
        self.assertContains(res_price, self.headphones.name)
        self.assertNotContains(res_price, self.lamp.name)

        # Sort by price ascending
        res_sort = self.client.get(url, {'sort': 'price_asc'})
        products_order = list(res_sort.context['products'])
        self.assertEqual(products_order, [self.lamp, self.headphones])

    def test_product_list_handles_invalid_filters_gracefully(self):
        url = reverse('store:product_list')
        res_bad_price = self.client.get(url, {'min_price': 'abc', 'max_price': '-5'})
        self.assertEqual(res_bad_price.status_code, 200)
        self.assertTrue(res_bad_price.context['filter_errors'])

        res_inverted = self.client.get(url, {'min_price': '200', 'max_price': '50'})
        self.assertEqual(res_inverted.status_code, 200)
        self.assertContains(res_inverted, 'Minimum price cannot exceed maximum price.')

        res_unknown_cat = self.client.get(url, {'category': 'does-not-exist'})
        self.assertEqual(res_unknown_cat.status_code, 200)
        self.assertContains(res_unknown_cat, 'No matching products found')

    def test_product_list_pagination_preserves_query_params(self):
        for i in range(14):
            Product.objects.create(
                category=self.electronics,
                name=f'Gadget Item {i}',
                description='Batch gadget.',
                price=Decimal('25.00') + i,
                stock=10,
            )

        url = reverse('store:product_list')
        res_p1 = self.client.get(url, {'category': self.electronics.slug, 'sort': 'price_asc'})
        self.assertEqual(res_p1.status_code, 200)
        self.assertEqual(len(res_p1.context['products']), 12)
        self.assertTrue(res_p1.context['page_obj'].has_next())
        self.assertContains(res_p1, f'category={self.electronics.slug}')
        self.assertContains(res_p1, 'sort=price_asc')

        res_p2 = self.client.get(url, {'category': self.electronics.slug, 'sort': 'price_asc', 'page': 2})
        self.assertEqual(res_p2.status_code, 200)
        self.assertEqual(len(res_p2.context['products']), 3)

    def test_product_detail_renders_and_handles_inactive_or_missing(self):
        res_ok = self.client.get(reverse('store:product_detail', kwargs={'slug': self.headphones.slug}))
        self.assertEqual(res_ok.status_code, 200)
        self.assertContains(res_ok, self.headphones.name)
        self.assertContains(res_ok, 'product-placeholder.svg')
        self.assertContains(res_ok, 'In Stock (15 available)')
        self.assertContains(res_ok, 'Add to Cart')

        res_out = self.client.get(reverse('store:product_detail', kwargs={'slug': self.lamp.slug}))
        self.assertEqual(res_out.status_code, 200)
        self.assertContains(res_out, 'Out of Stock')

        res_hidden = self.client.get(reverse('store:product_detail', kwargs={'slug': self.hidden_product.slug}))
        self.assertEqual(res_hidden.status_code, 404)

    def test_cart_add_post_creates_cart_item(self):
        res = self.client.post(
            reverse('store:cart_add', kwargs={'slug': self.headphones.slug}),
            data={'quantity': 2},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(CartItem.objects.get(product=self.headphones).quantity, 2)


class AuthenticationAndAccountTests(TestCase):
    """Verify Phase 4 registration, login, POST logout, account access control, and navbar state."""

    def setUp(self):
        self.existing_user = User.objects.create_user(
            username='existinguser',
            email='existing@example.com',
            first_name='Existing',
            last_name='Customer',
            password='StrongPassword987!',
        )

    def test_successful_registration_hashes_password_and_logs_in(self):
        response = self.client.post(
            reverse('store:register'),
            data={
                'username': 'newshopper',
                'first_name': 'Jane',
                'last_name': 'Doe',
                'email': 'Jane.Doe@Example.com',
                'password1': 'ShopSphereSecure99!',
                'password2': 'ShopSphereSecure99!',
            },
        )
        self.assertRedirects(response, reverse('store:home'))

        created = User.objects.get(username='newshopper')
        self.assertEqual(created.first_name, 'Jane')
        self.assertEqual(created.last_name, 'Doe')
        self.assertEqual(created.email, 'jane.doe@example.com')
        self.assertNotEqual(created.password, 'ShopSphereSecure99!')
        self.assertTrue(created.check_password('ShopSphereSecure99!'))
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_registration_rejects_duplicate_username_and_email(self):
        res_dup_user = self.client.post(
            reverse('store:register'),
            data={
                'username': 'ExistingUser',
                'first_name': 'Test',
                'last_name': 'User',
                'email': 'unique@example.com',
                'password1': 'ShopSphereSecure99!',
                'password2': 'ShopSphereSecure99!',
            },
        )
        self.assertEqual(res_dup_user.status_code, 200)
        self.assertContains(res_dup_user, 'A user with that username already exists.')

        res_dup_email = self.client.post(
            reverse('store:register'),
            data={
                'username': 'anotheruser',
                'first_name': 'Test',
                'last_name': 'User',
                'email': 'EXISTING@example.com',
                'password1': 'ShopSphereSecure99!',
                'password2': 'ShopSphereSecure99!',
            },
        )
        self.assertEqual(res_dup_email.status_code, 200)
        self.assertContains(res_dup_email, 'An account with this email address already exists.')
        self.assertEqual(User.objects.count(), 1)

    def test_registration_rejects_weak_or_mismatched_passwords(self):
        res_mismatch = self.client.post(
            reverse('store:register'),
            data={
                'username': 'userone',
                'first_name': 'One',
                'last_name': 'User',
                'email': 'one@example.com',
                'password1': 'ShopSphereSecure99!',
                'password2': 'DifferentPassword99!',
            },
        )
        self.assertEqual(res_mismatch.status_code, 200)
        self.assertFalse(res_mismatch.context['form'].is_valid())

        res_weak = self.client.post(
            reverse('store:register'),
            data={
                'username': 'usertwo',
                'first_name': 'Two',
                'last_name': 'User',
                'email': 'two@example.com',
                'password1': '123456',
                'password2': '123456',
            },
        )
        self.assertEqual(res_weak.status_code, 200)
        self.assertFalse(res_weak.context['form'].is_valid())
        self.assertEqual(User.objects.count(), 1)

    def test_login_success_failure_and_next_redirect(self):
        # Unsuccessful login
        res_bad = self.client.post(
            reverse('store:login'),
            data={'username': 'existinguser', 'password': 'WrongPassword123'},
        )
        self.assertEqual(res_bad.status_code, 200)
        self.assertFalse(res_bad.wsgi_request.user.is_authenticated)
        self.assertContains(res_bad, 'Please enter a correct username and password')

        # Successful login with safe next parameter
        account_url = reverse('store:account')
        res_ok = self.client.post(
            f"{reverse('store:login')}?next={account_url}",
            data={'username': 'existinguser', 'password': 'StrongPassword987!', 'next': account_url},
        )
        self.assertRedirects(res_ok, account_url)
        self.assertTrue(res_ok.wsgi_request.user.is_authenticated)

    def test_logout_requires_post_and_redirects_home(self):
        self.client.force_login(self.existing_user)

        # GET logout must be rejected (405 Method Not Allowed)
        res_get = self.client.get(reverse('store:logout'))
        self.assertEqual(res_get.status_code, 405)

        # POST logout succeeds and redirects to homepage
        res_post = self.client.post(reverse('store:logout'))
        self.assertRedirects(res_post, reverse('store:home'))
        self.assertFalse(res_post.wsgi_request.user.is_authenticated)

    def test_account_page_requires_login_and_displays_user_info(self):
        account_url = reverse('store:account')
        res_anon = self.client.get(account_url)
        self.assertRedirects(res_anon, f"{reverse('store:login')}?next={account_url}")

        self.client.force_login(self.existing_user)
        res_auth = self.client.get(account_url)
        self.assertEqual(res_auth.status_code, 200)
        self.assertContains(res_auth, 'existinguser')
        self.assertContains(res_auth, 'Existing Customer')
        self.assertContains(res_auth, 'existing@example.com')

    def test_navbar_switches_between_guest_and_authenticated_links(self):
        res_guest = self.client.get(reverse('store:home'))
        self.assertContains(res_guest, reverse('store:login'))
        self.assertContains(res_guest, reverse('store:register'))
        self.assertNotContains(res_guest, reverse('store:account'))
        self.assertNotContains(res_guest, reverse('store:logout'))

        self.client.force_login(self.existing_user)
        res_auth = self.client.get(reverse('store:home'))
        self.assertContains(res_auth, reverse('store:account'))
        self.assertContains(res_auth, reverse('store:logout'))
        self.assertNotContains(res_auth, reverse('store:register'))


class CatalogAuditAndEnhancementTests(TestCase):
    """Verify Phase 5 catalog search, combined filtering, active-only enforcement, and query efficiency."""

    def setUp(self):
        self.audio = Category.objects.create(name='Audio Gear')
        self.office = Category.objects.create(name='Office Supplies')
        self.inactive_cat = Category.objects.create(name='Discontinued', is_active=False)

        self.earbuds = Product.objects.create(
            category=self.audio,
            name='Pro Sound Earbuds',
            short_description='Compact Bluetooth audio.',
            description='Crystal clear wireless audio with charging case.',
            price=Decimal('59.00'),
            stock=20,
            rating=Decimal('4.40'),
        )
        self.speaker = Product.objects.create(
            category=self.audio,
            name='Studio Monitor Speaker',
            short_description='Balanced acoustic sound.',
            description='Bookshelf WIRELESS speaker for studio clarity.',
            price=Decimal('189.00'),
            stock=8,
            rating=Decimal('4.80'),
        )
        self.chair = Product.objects.create(
            category=self.office,
            name='Ergonomic Mesh Chair',
            short_description='Lumbar support seating.',
            description='Breathable office chair built for wireless workspaces.',
            price=Decimal('249.00'),
            stock=4,
            rating=Decimal('4.60'),
        )
        self.inactive_cat_product = Product.objects.create(
            category=self.inactive_cat,
            name='Legacy Wireless Dock',
            description='Product in an inactive category.',
            price=Decimal('49.00'),
            stock=5,
            is_active=True,
        )

    def test_case_insensitive_title_and_description_search(self):
        url = reverse('store:product_list')

        res_title = self.client.get(url, {'q': 'eArBuDs'})
        self.assertEqual(list(res_title.context['products']), [self.earbuds])

        res_desc = self.client.get(url, {'q': 'wireless'})
        products = list(res_desc.context['products'])
        self.assertIn(self.earbuds, products)
        self.assertIn(self.speaker, products)
        self.assertIn(self.chair, products)
        self.assertNotIn(self.inactive_cat_product, products)

    def test_products_in_inactive_category_are_hidden_everywhere(self):
        res_home = self.client.get(reverse('store:home'))
        self.assertNotContains(res_home, self.inactive_cat_product.name)

        res_list = self.client.get(reverse('store:product_list'))
        self.assertNotContains(res_list, self.inactive_cat_product.name)

        res_detail = self.client.get(
            reverse('store:product_detail', kwargs={'slug': self.inactive_cat_product.slug})
        )
        self.assertEqual(res_detail.status_code, 404)

    def test_combined_search_category_price_and_sorting_filters(self):
        url = reverse('store:product_list')
        # Match 'wireless' in Audio Gear between $50 and $200 sorted descending by price
        res_desc = self.client.get(
            url,
            {
                'q': 'wireless',
                'category': self.audio.slug,
                'min_price': '50',
                'max_price': '200',
                'sort': 'price_desc',
            },
        )
        self.assertEqual(res_desc.status_code, 200)
        self.assertEqual(list(res_desc.context['products']), [self.speaker, self.earbuds])
        self.assertContains(res_desc, 'Active Filters:')
        self.assertContains(res_desc, 'Sort: Price: High to Low')

        # Same filters sorted ascending by price
        res_asc = self.client.get(
            url,
            {
                'q': 'wireless',
                'category': self.audio.slug,
                'min_price': '50',
                'max_price': '200',
                'sort': 'price_asc',
            },
        )
        self.assertEqual(list(res_asc.context['products']), [self.earbuds, self.speaker])

    def test_malformed_price_and_sort_parameters_show_friendly_messages(self):
        url = reverse('store:product_list')
        res = self.client.get(
            url,
            {'min_price': 'NaN', 'max_price': 'Infinity', 'sort': 'nonexistent', 'page': 'notanumber'},
        )
        self.assertEqual(res.status_code, 200)
        errors = res.context['filter_errors']
        self.assertIn('Minimum price must be a finite number.', errors)
        self.assertIn('Maximum price must be a finite number.', errors)
        self.assertIn('Unsupported sort option selected; showing newest products instead.', errors)
        self.assertEqual(res.context['sort_option'], 'newest')

    def test_empty_search_results_display_friendly_empty_state(self):
        res = self.client.get(reverse('store:product_list'), {'q': 'zzznomatch999'})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'No matching products found')
        self.assertContains(res, 'Reset All Filters')

    def test_product_list_uses_constant_bounded_queries(self):
        for i in range(10):
            Product.objects.create(
                category=self.audio,
                name=f'Studio Cable {i}',
                description='Shielded audio cable.',
                price=Decimal('15.00') + i,
                stock=10,
            )

        url = reverse('store:product_list')
        with self.assertNumQueries(4):
            res = self.client.get(url, {'category': self.audio.slug, 'sort': 'price_asc'})
        self.assertEqual(res.status_code, 200)


class ShoppingCartAndWishlistTests(TestCase):
    """Verify Phase 6 guest & user cart operations, stock validation, merge on login, and wishlist."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='cartuser',
            email='cart@example.com',
            password='StrongPassword987!',
        )
        self.other_user = User.objects.create_user(
            username='otheruser',
            email='other@example.com',
            password='StrongPassword987!',
        )
        self.category = Category.objects.create(name='Gadgets')
        self.headphones = Product.objects.create(
            category=self.category,
            name='Studio Headphones',
            description='Over-ear headphones.',
            price=Decimal('500.00'),
            stock=5,
        )
        self.mouse = Product.objects.create(
            category=self.category,
            name='Wireless Mouse',
            description='Ergonomic mouse.',
            price=Decimal('300.00'),
            stock=3,
        )
        self.out_of_stock = Product.objects.create(
            category=self.category,
            name='Sold Out Dock',
            description='Currently unavailable.',
            price=Decimal('900.00'),
            stock=0,
        )

    def test_guest_cart_add_update_remove_and_shipping_threshold(self):
        # Add 1 x ₹500 (below ₹750 free shipping -> ₹49 shipping)
        res_add = self.client.post(
            reverse('store:cart_add', kwargs={'slug': self.headphones.slug}),
            data={'quantity': 1},
            follow=True,
        )
        self.assertEqual(res_add.status_code, 200)
        res_cart = self.client.get(reverse('store:cart_detail'))
        self.assertEqual(res_cart.context['subtotal'], Decimal('500.00'))
        self.assertEqual(res_cart.context['shipping_cost'], Decimal('49.00'))
        self.assertEqual(res_cart.context['estimated_total'], Decimal('549.00'))

        cart_item = CartItem.objects.get(product=self.headphones)

        # Update to 3 x ₹500 = ₹1500 (>= ₹750 -> FREE shipping)
        self.client.post(
            reverse('store:cart_update', kwargs={'item_id': cart_item.id}),
            data={'quantity': 3},
        )
        # Decrease quantity from 3 -> 2
        self.client.post(
            reverse('store:cart_update', kwargs={'item_id': cart_item.id}),
            data={'quantity': 2},
        )
        # Add 1 x mouse (₹300) -> subtotal = 2*500 + 1*300 = ₹1300.00
        self.client.post(
            reverse('store:cart_add', kwargs={'slug': self.mouse.slug}),
            data={'quantity': 1},
        )
        res_cart2 = self.client.get(reverse('store:cart_detail'))
        self.assertEqual(res_cart2.context['item_count'], 3)
        self.assertEqual(res_cart2.context['subtotal'], Decimal('1300.00'))
        self.assertEqual(res_cart2.context['shipping_cost'], Decimal('0.00'))
        self.assertEqual(res_cart2.context['estimated_total'], Decimal('1300.00'))

        # Exceeding stock is rejected safely
        res_over = self.client.post(
            reverse('store:cart_update', kwargs={'item_id': cart_item.id}),
            data={'quantity': 99},
            follow=True,
        )
        self.assertContains(res_over, 'Only 5 unit(s)')
        cart_item.refresh_from_db()
        self.assertEqual(cart_item.quantity, 2)

        # Remove items
        self.client.post(reverse('store:cart_remove', kwargs={'item_id': cart_item.id}))
        mouse_item = CartItem.objects.get(product=self.mouse)
        self.client.post(reverse('store:cart_update', kwargs={'item_id': mouse_item.id}), data={'quantity': 0})
        self.assertEqual(CartItem.objects.count(), 0)

    def test_guest_cannot_access_or_modify_another_guests_cart(self):
        guest_a = self.client
        guest_b = self.client_class()

        guest_a.post(reverse('store:cart_add', kwargs={'slug': self.headphones.slug}), data={'quantity': 1})
        guest_b.post(reverse('store:cart_add', kwargs={'slug': self.mouse.slug}), data={'quantity': 1})

        a_item = CartItem.objects.get(product=self.headphones)
        res_b_cart = guest_b.get(reverse('store:cart_detail'))
        self.assertNotContains(res_b_cart, self.headphones.name)
        self.assertContains(res_b_cart, self.mouse.name)

        # Guest B attempting to update or delete Guest A's CartItem must fail (404)
        res_update = guest_b.post(reverse('store:cart_update', kwargs={'item_id': a_item.id}), data={'quantity': 4})
        self.assertEqual(res_update.status_code, 404)
        res_remove = guest_b.post(reverse('store:cart_remove', kwargs={'item_id': a_item.id}))
        self.assertEqual(res_remove.status_code, 404)
        a_item.refresh_from_db()
        self.assertEqual(a_item.quantity, 1)

    def test_wishlist_requires_authentication_and_prevents_duplicates(self):
        # Anonymous users are redirected to login for all wishlist routes
        for route in (
            reverse('store:wishlist_detail'),
            reverse('store:wishlist_toggle', kwargs={'slug': self.headphones.slug}),
            reverse('store:wishlist_remove', kwargs={'item_id': 1}),
            reverse('store:wishlist_move_to_cart', kwargs={'item_id': 1}),
        ):
            res = self.client.post(route) if 'detail' not in route else self.client.get(route)
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse('store:login'), res['Location'])

        # Duplicate wishlist entries are prevented at the database level
        wishlist = Wishlist.objects.create(user=self.user)
        WishlistItem.objects.create(wishlist=wishlist, product=self.headphones)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WishlistItem.objects.create(wishlist=wishlist, product=self.headphones)

        # Inactive product hidden from wishlist count & detail
        inactive_prod = Product.objects.create(
            category=self.category,
            name='Retired Item',
            description='No longer sold.',
            price=Decimal('199.00'),
            stock=2,
            is_active=False,
        )
        WishlistItem.objects.create(wishlist=wishlist, product=inactive_prod)
        self.client.force_login(self.user)
        res_wl = self.client.get(reverse('store:wishlist_detail'))
        self.assertEqual(res_wl.context['wishlist_item_count'], 1)
        self.assertNotContains(res_wl, 'Retired Item')

    def test_out_of_stock_product_cannot_be_added_to_cart(self):
        res = self.client.post(
            reverse('store:cart_add', kwargs={'slug': self.out_of_stock.slug}),
            data={'quantity': 1},
            follow=True,
        )
        self.assertContains(res, 'currently out of stock')
        self.assertEqual(CartItem.objects.count(), 0)

    def test_guest_cart_merges_into_user_cart_on_login(self):
        # User already has 1 x headphones in account cart
        existing_cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=existing_cart, product=self.headphones, quantity=1)

        # Guest adds 2 x headphones and 1 x mouse
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.headphones.slug}), data={'quantity': 2})
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.mouse.slug}), data={'quantity': 1})

        # Guest signs in -> carts should merge (3 x headphones, 1 x mouse)
        res_login = self.client.post(
            reverse('store:login'),
            data={'username': 'cartuser', 'password': 'StrongPassword987!'},
        )
        self.assertRedirects(res_login, reverse('store:home'))

        user_cart = Cart.objects.get(user=self.user)
        self.assertEqual(user_cart.items.get(product=self.headphones).quantity, 3)
        self.assertEqual(user_cart.items.get(product=self.mouse).quantity, 1)
        self.assertEqual(Cart.objects.filter(user__isnull=True).count(), 0)

    def test_user_cannot_modify_another_users_cart_item(self):
        other_cart = Cart.objects.create(user=self.other_user)
        other_item = CartItem.objects.create(cart=other_cart, product=self.headphones, quantity=1)

        self.client.force_login(self.user)
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.mouse.slug}), data={'quantity': 1})

        res_update = self.client.post(
            reverse('store:cart_update', kwargs={'item_id': other_item.id}),
            data={'quantity': 2},
        )
        self.assertEqual(res_update.status_code, 404)

        res_remove = self.client.post(reverse('store:cart_remove', kwargs={'item_id': other_item.id}))
        self.assertEqual(res_remove.status_code, 404)

    def test_wishlist_toggle_remove_and_move_to_cart(self):
        self.client.force_login(self.user)

        # Toggle on
        res_on = self.client.post(
            reverse('store:wishlist_toggle', kwargs={'slug': self.headphones.slug}),
            follow=True,
        )
        self.assertContains(res_on, 'Saved &quot;Studio Headphones&quot; to your wishlist.')
        self.assertEqual(WishlistItem.objects.filter(wishlist__user=self.user).count(), 1)

        wishlist_item = WishlistItem.objects.get(wishlist__user=self.user, product=self.headphones)

        # Move to cart
        res_move = self.client.post(
            reverse('store:wishlist_move_to_cart', kwargs={'item_id': wishlist_item.id}),
            follow=True,
        )
        self.assertEqual(res_move.status_code, 200)
        self.assertEqual(WishlistItem.objects.filter(wishlist__user=self.user).count(), 0)
        self.assertEqual(CartItem.objects.get(cart__user=self.user, product=self.headphones).quantity, 1)

        # Toggle off after re-adding
        self.client.post(reverse('store:wishlist_toggle', kwargs={'slug': self.mouse.slug}))
        self.assertEqual(WishlistItem.objects.filter(wishlist__user=self.user).count(), 1)
        self.client.post(reverse('store:wishlist_toggle', kwargs={'slug': self.mouse.slug}))
        self.assertEqual(WishlistItem.objects.filter(wishlist__user=self.user).count(), 0)


class SeedProductsCommandTests(TestCase):
    """Verify seed_products populates >= 20 products idempotently without harming existing records."""

    def test_seed_products_is_idempotent_and_preserves_existing_data(self):
        existing_user = User.objects.create_user(username='keepme', password='Password123!')
        custom_cat = Category.objects.create(name='Custom')
        custom_product = Product.objects.create(
            category=custom_cat,
            name='Custom Preserved Item',
            sku='CUSTOM-001',
            description='Should remain untouched.',
            price=Decimal('999.00'),
            stock=5,
        )

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                call_command('seed_products', '--offline-fallback')
                first_count = Product.objects.count()
                self.assertGreaterEqual(first_count, 26)
                for name in ('Electronics', 'Clothing', 'Shoes', 'Accessories', 'Home & Living'):
                    self.assertTrue(Category.objects.filter(name=name).exists())

                seeded = Product.objects.filter(sku__startswith='SS-')
                self.assertEqual(seeded.count(), 25)
                for prod in seeded:
                    self.assertTrue(prod.image)
                    self.assertTrue(Path(prod.image.path).is_file())

                # Run again -> no duplicates created, existing data intact
                call_command('seed_products', '--offline-fallback')
                self.assertEqual(Product.objects.count(), first_count)
                self.assertTrue(User.objects.filter(pk=existing_user.pk).exists())
                self.assertTrue(Product.objects.filter(pk=custom_product.pk).exists())


class ShippingAddressAndCheckoutOrderTests(TestCase):
    """Verify Phase 7 shipping addresses, COD checkout, stock reduction, and order tracking."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='buyer',
            email='buyer@example.com',
            first_name='Aarav',
            last_name='Sharma',
            password='StrongPassword987!',
        )
        self.other_user = User.objects.create_user(
            username='stranger',
            email='stranger@example.com',
            password='StrongPassword987!',
        )
        self.category = Category.objects.create(name='Electronics')
        self.headphones = Product.objects.create(
            category=self.category,
            name='Studio Headphones',
            description='Noise cancelling headphones.',
            price=Decimal('500.00'),
            stock=5,
        )
        self.charger = Product.objects.create(
            category=self.category,
            name='Fast Charger',
            description='65W GaN charger.',
            price=Decimal('400.00'),
            stock=4,
        )

    def _create_address(self, user, line1='10 MG Road', is_default=True):
        return ShippingAddress.objects.create(
            user=user,
            full_name='Aarav Sharma',
            phone='+919876543210',
            address_line_1=line1,
            city='Bengaluru',
            state='Karnataka',
            postal_code='560001',
            country='India',
            is_default=is_default,
        )

    def test_address_crud_default_and_ownership_protection(self):
        self.client.force_login(self.user)

        # Create first address -> automatically marked default
        res_create = self.client.post(
            reverse('store:address_create'),
            data={
                'full_name': 'Aarav Sharma',
                'phone': '+91 9876543210',
                'address_line_1': '22 Residency Road',
                'address_line_2': 'Apt 4B',
                'city': 'Bengaluru',
                'state': 'Karnataka',
                'postal_code': '560025',
                'country': 'India',
                'is_default': False,
            },
        )
        self.assertRedirects(res_create, reverse('store:address_list'))
        addr1 = ShippingAddress.objects.get(user=self.user)
        self.assertTrue(addr1.is_default)

        # Edit own address
        res_edit = self.client.post(
            reverse('store:address_edit', kwargs={'pk': addr1.pk}),
            data={
                'full_name': 'Aarav S.',
                'phone': '+91 9876543210',
                'address_line_1': '24 Residency Road',
                'address_line_2': '',
                'city': 'Bengaluru',
                'state': 'Karnataka',
                'postal_code': '560025',
                'country': 'India',
                'is_default': True,
            },
        )
        self.assertRedirects(res_edit, reverse('store:address_list'))
        addr1.refresh_from_db()
        self.assertEqual(addr1.address_line_1, '24 Residency Road')

        # Other user cannot edit, set default, or delete addr1
        self.client.force_login(self.other_user)
        self.assertEqual(
            self.client.get(reverse('store:address_edit', kwargs={'pk': addr1.pk})).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('store:address_set_default', kwargs={'pk': addr1.pk})).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('store:address_delete', kwargs={'pk': addr1.pk})).status_code,
            404,
        )
        self.assertTrue(ShippingAddress.objects.filter(pk=addr1.pk).exists())

        # Owner deletes address
        self.client.force_login(self.user)
        res_del = self.client.post(reverse('store:address_delete', kwargs={'pk': addr1.pk}))
        self.assertRedirects(res_del, reverse('store:address_list'))
        self.assertFalse(ShippingAddress.objects.filter(pk=addr1.pk).exists())

    def test_checkout_requires_authentication(self):
        checkout_url = reverse('store:checkout')
        res = self.client.get(checkout_url)
        self.assertRedirects(res, f"{reverse('store:login')}?next={checkout_url}")

    def test_successful_cod_order_snapshots_stock_reduction_and_cart_clear(self):
        address = self._create_address(self.user)
        self.client.force_login(self.user)
        # Add 1 x ₹500 + 1 x ₹400 = ₹900 (>= ₹750 -> FREE shipping)
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.headphones.slug}), data={'quantity': 1})
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.charger.slug}), data={'quantity': 1})

        res_get = self.client.get(reverse('store:checkout'))
        self.assertEqual(res_get.status_code, 200)
        token = res_get.context['checkout_token']

        # Attempt browser tampering of price/total in POST; server must ignore them
        res_post = self.client.post(
            reverse('store:checkout'),
            data={
                'checkout_token': token,
                'address_choice': str(address.id),
                'payment_method': Order.PaymentMethod.COD,
                'notes': 'Ring bell twice.',
                'total_amount': '1.00',
                'shipping_cost': '0.00',
            },
        )
        order = Order.objects.get(user=self.user)
        self.assertRedirects(
            res_post,
            reverse('store:order_confirmation', kwargs={'order_number': order.order_number}),
        )

        # Verify order fields, COD defaults, totals, and snapshots
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(order.payment_method, Order.PaymentMethod.COD)
        self.assertEqual(order.payment_status, Order.PaymentStatus.PENDING)
        self.assertEqual(order.subtotal, Decimal('900.00'))
        self.assertEqual(order.shipping_cost, Decimal('0.00'))
        self.assertEqual(order.total_amount, Decimal('900.00'))
        self.assertEqual(order.shipping_full_name, address.full_name)
        self.assertEqual(order.shipping_address_line_1, address.address_line_1)

        # Verify stock was reduced and cart cleared
        self.headphones.refresh_from_db()
        self.charger.refresh_from_db()
        self.assertEqual(self.headphones.stock, 4)
        self.assertEqual(self.charger.stock, 3)
        self.assertEqual(CartItem.objects.filter(cart__user=self.user).count(), 0)

        # Mutate product name & price later -> OrderItem snapshot remains immutable
        self.headphones.name = 'Renamed Headphones'
        self.headphones.price = Decimal('999.00')
        self.headphones.save()
        order_item = order.items.get(product=self.headphones)
        self.assertEqual(order_item.product_name, 'Studio Headphones')
        self.assertEqual(order_item.unit_price, Decimal('500.00'))

        # Duplicate submission with the same checkout_token must NOT create a second order
        res_dup = self.client.post(
            reverse('store:checkout'),
            data={
                'checkout_token': token,
                'address_choice': str(address.id),
                'payment_method': Order.PaymentMethod.COD,
            },
        )
        self.assertRedirects(
            res_dup,
            reverse('store:order_confirmation', kwargs={'order_number': order.order_number}),
        )
        self.assertEqual(Order.objects.filter(user=self.user).count(), 1)

    def test_checkout_with_inline_new_address_and_shipping_fee(self):
        self.client.force_login(self.user)
        # 1 x ₹400 (< ₹750 -> ₹49 shipping, total ₹449)
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.charger.slug}), data={'quantity': 1})

        res_get = self.client.get(reverse('store:checkout'))
        token = res_get.context['checkout_token']

        res_post = self.client.post(
            reverse('store:checkout'),
            data={
                'checkout_token': token,
                'address_choice': 'new',
                'full_name': 'Aarav Sharma',
                'phone': '+91 9876543210',
                'address_line_1': '55 Brigade Road',
                'address_line_2': '',
                'city': 'Bengaluru',
                'state': 'Karnataka',
                'postal_code': '560001',
                'country': 'India',
                'is_default': 'on',
                'payment_method': Order.PaymentMethod.COD,
            },
        )
        order = Order.objects.get(user=self.user)
        self.assertRedirects(
            res_post,
            reverse('store:order_confirmation', kwargs={'order_number': order.order_number}),
        )
        self.assertEqual(order.subtotal, Decimal('400.00'))
        self.assertEqual(order.shipping_cost, Decimal('49.00'))
        self.assertEqual(order.total_amount, Decimal('449.00'))
        self.assertEqual(ShippingAddress.objects.filter(user=self.user).count(), 1)

    def test_insufficient_stock_and_inactive_product_block_order_without_side_effects(self):
        address = self._create_address(self.user)
        self.client.force_login(self.user)
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.headphones.slug}), data={'quantity': 3})

        # Simulate stock dropping to 1 before customer clicks Place Order
        self.headphones.stock = 1
        self.headphones.save(update_fields=['stock'])

        res_get = self.client.get(reverse('store:checkout'))
        token = res_get.context['checkout_token']
        res_fail = self.client.post(
            reverse('store:checkout'),
            data={
                'checkout_token': token,
                'address_choice': str(address.id),
                'payment_method': Order.PaymentMethod.COD,
            },
        )
        self.assertEqual(res_fail.status_code, 200)
        self.assertContains(res_fail, 'Insufficient stock')
        self.assertEqual(Order.objects.count(), 0)
        self.headphones.refresh_from_db()
        self.assertEqual(self.headphones.stock, 1)
        self.assertEqual(CartItem.objects.filter(cart__user=self.user).count(), 1)

        # Simulate product becoming inactive before checkout
        self.headphones.stock = 5
        self.headphones.is_active = False
        self.headphones.save(update_fields=['stock', 'is_active'])

        res_inactive = self.client.post(
            reverse('store:checkout'),
            data={
                'checkout_token': token,
                'address_choice': str(address.id),
                'payment_method': Order.PaymentMethod.COD,
            },
        )
        self.assertEqual(res_inactive.status_code, 200)
        self.assertContains(res_inactive, 'no longer available')
        self.assertEqual(Order.objects.count(), 0)

    def test_order_history_tracking_and_ownership_isolation(self):
        address = self._create_address(self.user)
        order = Order.objects.create(
            user=self.user,
            shipping_address=address,
            shipping_full_name=address.full_name,
            shipping_phone=address.phone,
            shipping_address_line_1=address.address_line_1,
            shipping_city=address.city,
            shipping_state=address.state,
            shipping_postal_code=address.postal_code,
            shipping_country=address.country,
            status=Order.Status.SHIPPED,
            payment_method=Order.PaymentMethod.COD,
            payment_status=Order.PaymentStatus.PENDING,
            subtotal=Decimal('500.00'),
            shipping_cost=Decimal('49.00'),
            total_amount=Decimal('549.00'),
        )
        OrderItem.objects.create(
            order=order,
            product=self.headphones,
            product_name=self.headphones.name,
            unit_price=self.headphones.price,
            quantity=1,
        )

        # Another customer must not see this order
        self.client.force_login(self.other_user)
        self.assertEqual(
            self.client.get(reverse('store:order_detail', kwargs={'order_number': order.order_number})).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse('store:order_confirmation', kwargs={'order_number': order.order_number})).status_code,
            404,
        )
        res_other_list = self.client.get(reverse('store:order_list'))
        self.assertNotContains(res_other_list, order.order_number)

        # Owner sees order in /orders/ and tracking steps in /orders/<order_number>/
        self.client.force_login(self.user)
        res_list = self.client.get(reverse('store:order_list'))
        self.assertEqual(res_list.status_code, 200)
        self.assertContains(res_list, order.order_number)

        res_detail = self.client.get(
            reverse('store:order_detail', kwargs={'order_number': order.order_number})
        )
        self.assertEqual(res_detail.status_code, 200)
        for step_label in ('Pending', 'Confirmed', 'Processing', 'Shipped', 'Delivered'):
            self.assertContains(res_detail, step_label)

        # Cancelled order displays dedicated cancelled state
        order.status = Order.Status.CANCELLED
        order.save(update_fields=['status'])
        res_cancelled = self.client.get(
            reverse('store:order_detail', kwargs={'order_number': order.order_number})
        )
        self.assertContains(res_cancelled, 'Order Cancelled')


class AdminDashboardAndAnalyticsTests(TestCase):
    """Verify Phase 8 staff dashboard permissions, analytics, inventory, customers, and order controls."""

    def setUp(self):
        self.superuser = User.objects.create_superuser(
            username='adminuser',
            email='admin@example.com',
            password='AdminPassword987!',
        )
        self.readonly_staff = User.objects.create_user(
            username='staffviewer',
            email='viewer@example.com',
            password='StaffPassword987!',
            is_staff=True,
        )
        self.customer1 = User.objects.create_user(
            username='cust1',
            email='cust1@example.com',
            first_name='Priya',
            last_name='Nair',
            password='CustomerPassword987!',
        )
        self.customer2 = User.objects.create_user(
            username='cust2',
            email='cust2@example.com',
            first_name='Rohan',
            last_name='Verma',
            password='CustomerPassword987!',
        )

        self.cat = Category.objects.create(name='Electronics')
        self.prod_healthy = Product.objects.create(
            category=self.cat,
            name='Wireless Headphones',
            sku='SKU-H1',
            description='Healthy stock product.',
            price=Decimal('1000.00'),
            stock=20,
            is_featured=True,
        )
        self.prod_low = Product.objects.create(
            category=self.cat,
            name='USB-C Hub',
            sku='SKU-L1',
            description='Low stock product.',
            price=Decimal('500.00'),
            stock=3,
        )
        self.prod_out = Product.objects.create(
            category=self.cat,
            name='Sold Out Webcam',
            sku='SKU-O1',
            description='Out of stock product.',
            price=Decimal('1500.00'),
            stock=0,
            is_active=False,
        )

        def _mk_order(user, status, payment_status, subtotal, shipping, total):
            return Order.objects.create(
                user=user,
                shipping_full_name=user.get_full_name() or user.username,
                shipping_phone='+919876543210',
                shipping_address_line_1='100 Park Street',
                shipping_city='Mumbai',
                shipping_state='Maharashtra',
                shipping_postal_code='400001',
                shipping_country='India',
                status=status,
                payment_method=Order.PaymentMethod.COD,
                payment_status=payment_status,
                subtotal=subtotal,
                shipping_cost=shipping,
                total_amount=total,
            )

        # 1. Delivered + Paid -> counts in gross_order_value AND collected_revenue
        self.order_paid = _mk_order(
            self.customer1,
            Order.Status.DELIVERED,
            Order.PaymentStatus.PAID,
            Decimal('2000.00'),
            Decimal('0.00'),
            Decimal('2000.00'),
        )
        OrderItem.objects.create(
            order=self.order_paid,
            product=self.prod_healthy,
            product_name=self.prod_healthy.name,
            unit_price=Decimal('1000.00'),
            quantity=2,
        )

        # 2. Pending + Pending COD -> counts in gross_order_value & cod_pending_collection, NOT collected_revenue
        self.order_pending = _mk_order(
            self.customer1,
            Order.Status.PENDING,
            Order.PaymentStatus.PENDING,
            Decimal('500.00'),
            Decimal('49.00'),
            Decimal('549.00'),
        )
        OrderItem.objects.create(
            order=self.order_pending,
            product=self.prod_low,
            product_name=self.prod_low.name,
            unit_price=Decimal('500.00'),
            quantity=1,
        )

        # 3. Cancelled (even if marked paid previously) -> NEVER counts in revenue or best-sellers
        self.order_cancelled = _mk_order(
            self.customer2,
            Order.Status.CANCELLED,
            Order.PaymentStatus.PAID,
            Decimal('4500.00'),
            Decimal('0.00'),
            Decimal('4500.00'),
        )
        OrderItem.objects.create(
            order=self.order_cancelled,
            product=self.prod_out,
            product_name=self.prod_out.name,
            unit_price=Decimal('1500.00'),
            quantity=3,
        )

    def test_dashboard_access_control_for_anonymous_customer_and_staff(self):
        dash_url = reverse('store:admin_dashboard')

        # Anonymous -> redirected to login
        res_anon = self.client.get(dash_url)
        self.assertRedirects(res_anon, f"{reverse('store:login')}?next={dash_url}")

        # Ordinary customer -> 403 Forbidden across dashboard routes
        self.client.force_login(self.customer1)
        for route in (
            dash_url,
            reverse('store:admin_inventory'),
            reverse('store:admin_customers'),
            reverse('store:admin_orders'),
        ):
            self.assertEqual(self.client.get(route).status_code, 403)

        # Staff user -> 200 OK
        self.client.force_login(self.readonly_staff)
        self.assertEqual(self.client.get(dash_url).status_code, 200)

    def test_dashboard_statistics_revenue_and_best_sellers(self):
        self.client.force_login(self.superuser)
        res = self.client.get(reverse('store:admin_dashboard'))
        self.assertEqual(res.status_code, 200)

        metrics = res.context['metrics']
        self.assertEqual(metrics['total_products'], 3)
        self.assertEqual(metrics['active_products'], 2)
        self.assertEqual(metrics['total_customers'], 2)
        self.assertEqual(metrics['total_orders'], 3)
        self.assertEqual(metrics['pending_orders'], 1)
        self.assertEqual(metrics['delivered_orders'], 1)
        self.assertEqual(metrics['cancelled_orders'], 1)
        self.assertEqual(metrics['low_stock_count'], 1)
        self.assertEqual(metrics['out_of_stock_count'], 1)

        # Non-cancelled order value: 2000.00 + 549.00 = 2549.00 (excludes 4500 cancelled)
        self.assertEqual(metrics['gross_order_value'], Decimal('2549.00'))
        # Collected paid revenue: 2000.00 only (excludes pending & cancelled)
        self.assertEqual(metrics['collected_revenue'], Decimal('2000.00'))
        self.assertEqual(metrics['cod_pending_collection'], Decimal('549.00'))

        # Best-selling products exclude cancelled order_item (prod_out qty 3)
        best = res.context['best_selling_products']
        self.assertEqual([row['product_id'] for row in best], [self.prod_healthy.id, self.prod_low.id])
        self.assertEqual(best[0]['units_sold'], 2)
        self.assertEqual(best[0]['gross_sales'], Decimal('2000.00'))

        # Daily and monthly summaries present
        self.assertTrue(len(res.context['daily_sales']) >= 1)
        self.assertTrue(len(res.context['monthly_sales']) >= 1)

    def test_inventory_filters_and_stock_update_permissions(self):
        # Staff without change_product gets 403 on stock mutation
        self.client.force_login(self.readonly_staff)
        res_denied = self.client.post(
            reverse('store:admin_update_stock', kwargs={'pk': self.prod_low.pk}),
            data={'stock': 15},
        )
        self.assertEqual(res_denied.status_code, 403)

        # Grant change_product permission -> succeeds
        change_perm = Permission.objects.get(codename='change_product')
        self.readonly_staff.user_permissions.add(change_perm)
        self.client.force_login(self.readonly_staff)

        res_low = self.client.get(reverse('store:admin_inventory'), {'stock_level': 'low'})
        self.assertEqual(list(res_low.context['products']), [self.prod_low])

        res_out = self.client.get(reverse('store:admin_inventory'), {'stock_level': 'out'})
        self.assertEqual(list(res_out.context['products']), [self.prod_out])

        res_inactive = self.client.get(reverse('store:admin_inventory'), {'active': 'inactive'})
        self.assertEqual(list(res_inactive.context['products']), [self.prod_out])

        res_featured = self.client.get(reverse('store:admin_inventory'), {'featured': 'featured'})
        self.assertEqual(list(res_featured.context['products']), [self.prod_healthy])

        # Negative stock rejected safely
        res_neg = self.client.post(
            reverse('store:admin_update_stock', kwargs={'pk': self.prod_low.pk}),
            data={'stock': -3},
            follow=True,
        )
        self.assertContains(res_neg, 'cannot be negative')
        self.prod_low.refresh_from_db()
        self.assertEqual(self.prod_low.stock, 3)

        # Valid stock update persists
        res_ok = self.client.post(
            reverse('store:admin_update_stock', kwargs={'pk': self.prod_low.pk}),
            data={'stock': 12},
            follow=True,
        )
        self.assertContains(res_ok, 'Updated stock')
        self.prod_low.refresh_from_db()
        self.assertEqual(self.prod_low.stock, 12)

    def test_customer_management_stats_and_no_password_exposure(self):
        self.client.force_login(self.superuser)
        res = self.client.get(reverse('store:admin_customers'))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'pbkdf2_sha256')
        self.assertNotContains(res, self.superuser.username)

        customers_by_username = {c.username: c for c in res.context['customers']}
        self.assertEqual(customers_by_username['cust1'].order_count, 2)
        self.assertEqual(customers_by_username['cust1'].total_order_value, Decimal('2549.00'))
        self.assertEqual(customers_by_username['cust2'].order_count, 1)
        self.assertEqual(customers_by_username['cust2'].total_order_value, Decimal('0.00'))

        res_detail = self.client.get(
            reverse('store:admin_customer_detail', kwargs={'user_id': self.customer1.pk})
        )
        self.assertEqual(res_detail.status_code, 200)
        self.assertContains(res_detail, self.order_paid.order_number)
        self.assertNotContains(res_detail, 'pbkdf2_sha256')

    def test_admin_order_filtering_permissions_and_status_transitions(self):
        # Staff without change_order cannot update order status
        self.client.force_login(self.readonly_staff)
        res_denied = self.client.post(
            reverse('store:admin_order_update', kwargs={'order_number': self.order_pending.order_number}),
            data={'status': Order.Status.CONFIRMED},
        )
        self.assertEqual(res_denied.status_code, 403)

        # Superuser filters dashboard orders
        self.client.force_login(self.superuser)
        res_filter = self.client.get(
            reverse('store:admin_orders'),
            {'status': Order.Status.PENDING, 'payment_status': Order.PaymentStatus.PENDING},
        )
        self.assertEqual(list(res_filter.context['orders']), [self.order_pending])

        # Invalid transition (Delivered -> Pending) is blocked
        res_invalid = self.client.post(
            reverse('store:admin_order_update', kwargs={'order_number': self.order_paid.order_number}),
            data={'status': Order.Status.PENDING},
            follow=True,
        )
        self.assertContains(res_invalid, 'Invalid status transition')
        self.order_paid.refresh_from_db()
        self.assertEqual(self.order_paid.status, Order.Status.DELIVERED)

        # Valid cancellation from Pending restores product stock
        initial_stock = self.prod_low.stock
        res_cancel = self.client.post(
            reverse('store:admin_order_update', kwargs={'order_number': self.order_pending.order_number}),
            data={'status': Order.Status.CANCELLED},
            follow=True,
        )
        self.assertEqual(res_cancel.status_code, 200)
        self.order_pending.refresh_from_db()
        self.prod_low.refresh_from_db()
        self.assertEqual(self.order_pending.status, Order.Status.CANCELLED)
        self.assertEqual(self.prod_low.stock, initial_stock + 1)

        # Django Admin Order changelist renders and enforces permissions
        res_dj_admin = self.client.get(reverse('admin:store_order_changelist'), {'status__exact': 'cancelled'})
        self.assertEqual(res_dj_admin.status_code, 200)
        self.assertContains(res_dj_admin, self.order_pending.order_number)


class FinalSecurityPerformanceAndErrorHandlingTests(TestCase):
    """Verify Phase 9 upload validation, error handling, 403/404 pages, and query bounds."""

    def setUp(self):
        self.user = User.objects.create_user(username='enduser', password='StrongPassword987!')
        self.staff = User.objects.create_user(username='staffone', password='StrongPassword987!', is_staff=True)
        self.cat = Category.objects.create(name='Books')
        self.cat2 = Category.objects.create(name='Audio')
        self.product = Product.objects.create(
            category=self.cat,
            name='Django Handbook',
            description='Practical guide.',
            price=Decimal('799.00'),
            stock=10,
        )
        self.product2 = Product.objects.create(
            category=self.cat2,
            name='Studio Mic',
            description='USB condenser microphone.',
            price=Decimal('2499.00'),
            stock=4,
        )

    def test_image_upload_validator_rejects_bad_extensions_and_oversized_files(self):
        bad_ext_file = SimpleUploadedFile('payload.txt', b'not an image', content_type='text/plain')
        prod_bad_ext = Product(
            category=self.cat,
            name='Bad Extension Item',
            description='Invalid file.',
            price=Decimal('100.00'),
            stock=1,
            image=bad_ext_file,
        )
        with self.assertRaises(ValidationError):
            prod_bad_ext.full_clean()

        oversized_file = SimpleUploadedFile('huge.jpg', b'x' * (5 * 1024 * 1024 + 10), content_type='image/jpeg')
        prod_huge = Product(
            category=self.cat,
            name='Oversized Item',
            description='Too large.',
            price=Decimal('100.00'),
            stock=1,
            image=oversized_file,
        )
        with self.assertRaises(ValidationError):
            prod_huge.full_clean()

    def test_invalid_inputs_and_error_responses_render_cleanly(self):
        # 404 on missing product & missing order
        res_404_prod = self.client.get(reverse('store:product_detail', kwargs={'slug': 'no-such-product'}))
        self.assertEqual(res_404_prod.status_code, 404)

        self.client.force_login(self.user)
        res_404_ord = self.client.get(reverse('store:order_detail', kwargs={'order_number': 'SS-INVALID-000'}))
        self.assertEqual(res_404_ord.status_code, 404)

        # 403 on non-staff accessing dashboard
        res_403 = self.client.get(reverse('store:admin_dashboard'))
        self.assertEqual(res_403.status_code, 403)
        self.assertContains(res_403, 'Staff Authorization Required', status_code=403)

        # Invalid cart quantity shows friendly message instead of 500
        res_bad_qty = self.client.post(
            reverse('store:cart_add', kwargs={'slug': self.product.slug}),
            data={'quantity': 'abc'},
            follow=True,
        )
        self.assertEqual(res_bad_qty.status_code, 200)
        self.assertContains(res_bad_qty, 'valid whole-number quantity')

        # Invalid shipping address form shows validation errors
        res_bad_addr = self.client.post(
            reverse('store:address_create'),
            data={'full_name': '', 'phone': 'bad', 'postal_code': '12'},
        )
        self.assertEqual(res_bad_addr.status_code, 200)
        self.assertFalse(res_bad_addr.context['form'].is_valid())

    def test_admin_inventory_category_filter_and_invalid_stock_input(self):
        self.client.force_login(self.staff)
        res_cat = self.client.get(reverse('store:admin_inventory'), {'category': self.cat2.slug})
        self.assertEqual(res_cat.status_code, 200)
        self.assertEqual(list(res_cat.context['products']), [self.product2])

        change_perm = Permission.objects.get(codename='change_product')
        self.staff.user_permissions.add(change_perm)
        self.client.force_login(self.staff)
        res_bad_stock = self.client.post(
            reverse('store:admin_update_stock', kwargs={'pk': self.product.pk}),
            data={'stock': 'notanumber'},
            follow=True,
        )
        self.assertContains(res_bad_stock, 'Invalid stock value')
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

    def test_authenticated_product_list_stays_query_efficient(self):
        self.client.force_login(self.user)
        self.client.post(reverse('store:cart_add', kwargs={'slug': self.product.slug}), data={'quantity': 1})
        url = reverse('store:product_list')
        # Auth session + user + nav_categories + cart sum + wishlist ids + categories + count + products = <= 9
        with self.assertNumQueries(8):
            res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['cart_item_count'], 1)


class VercelDeploymentConfigTests(SimpleTestCase):
    """Verify Vercel-compatible PostgreSQL, STORAGES, WSGI, and local SQLite preservation."""

    def test_local_default_uses_sqlite_and_filesystem_storage(self):
        self.assertEqual(settings.DATABASES['default']['ENGINE'], 'django.db.backends.sqlite3')
        self.assertEqual(
            settings.STORAGES['default']['BACKEND'],
            'django.core.files.storage.FileSystemStorage',
        )
        self.assertEqual(
            settings.STORAGES['staticfiles']['BACKEND'],
            'django.contrib.staticfiles.storage.StaticFilesStorage',
        )

    def test_database_url_helper_configures_postgresql_psycopg3(self):
        from config import settings as project_settings

        # Explicit / DATABASE_URL works
        parsed = project_settings._build_databases(
            env={'DATABASE_URL': 'postgresql://user:pass@primary.example.com:5432/shopsphere'}
        )
        self.assertEqual(parsed['default']['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(parsed['default']['NAME'], 'shopsphere')
        self.assertEqual(parsed['default']['HOST'], 'primary.example.com')

        # Fallback to Neon's SHOPSPHERE_DATABASE_DATABASE_URL when DATABASE_URL is absent
        neon_parsed = project_settings._build_databases(
            env={'SHOPSPHERE_DATABASE_DATABASE_URL': 'postgresql://user:pass@neon.example.com:5432/neondb'}
        )
        self.assertEqual(neon_parsed['default']['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(neon_parsed['default']['NAME'], 'neondb')
        self.assertEqual(neon_parsed['default']['HOST'], 'neon.example.com')

        # DATABASE_URL takes precedence when both variables are set
        both_parsed = project_settings._build_databases(
            env={
                'DATABASE_URL': 'postgresql://user:pass@primary.example.com:5432/shopsphere',
                'SHOPSPHERE_DATABASE_DATABASE_URL': 'postgresql://user:pass@neon.example.com:5432/neondb',
            }
        )
        self.assertEqual(both_parsed['default']['HOST'], 'primary.example.com')
        self.assertEqual(both_parsed['default']['NAME'], 'shopsphere')

        # Empty env falls back to local SQLite
        sqlite_parsed = project_settings._build_databases(env={})
        self.assertEqual(sqlite_parsed['default']['ENGINE'], 'django.db.backends.sqlite3')

    def test_storages_helper_switches_to_s3_when_bucket_configured(self):
        from config import settings as project_settings

        storages_cfg, media_url = project_settings._build_storages_and_media_url(
            {
                'AWS_STORAGE_BUCKET_NAME': 'shopsphere-media',
                'AWS_S3_REGION_NAME': 'ap-south-1',
                'AWS_MEDIA_LOCATION': 'media',
            }
        )
        self.assertEqual(storages_cfg['default']['BACKEND'], 'storages.backends.s3.S3Storage')
        self.assertEqual(storages_cfg['default']['OPTIONS']['bucket_name'], 'shopsphere-media')
        self.assertEqual(
            storages_cfg['staticfiles']['BACKEND'],
            'django.contrib.staticfiles.storage.StaticFilesStorage',
        )
        self.assertEqual(media_url, 'https://shopsphere-media.s3.amazonaws.com/media/')

    def test_wsgi_exposes_application_and_app_alias_with_proxy_headers(self):
        from config import wsgi

        self.assertTrue(callable(wsgi.application))
        self.assertIs(wsgi.app, wsgi.application)
        self.assertEqual(settings.SECURE_PROXY_SSL_HEADER, ('HTTP_X_FORWARDED_PROTO', 'https'))
        self.assertTrue(settings.USE_X_FORWARDED_HOST)
