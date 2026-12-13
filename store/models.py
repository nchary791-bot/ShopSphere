from decimal import Decimal
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import (
    FileExtensionValidator,
    MaxValueValidator,
    MinValueValidator,
    RegexValidator,
)

MAX_IMAGE_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_IMAGE_EXTENSIONS = ['jpg', 'jpeg', 'png', 'webp']


def validate_image_file_size(image_file):
    """Reject uploaded image files larger than 5 MB."""
    if image_file and getattr(image_file, 'size', 0) > MAX_IMAGE_UPLOAD_SIZE_BYTES:
        raise ValidationError('Image file size must not exceed 5 MB.')


IMAGE_VALIDATORS = [
    FileExtensionValidator(allowed_extensions=ALLOWED_IMAGE_EXTENSIONS),
    validate_image_file_size,
]
from django.db import models, transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.text import slugify


def _generate_unique_slug(instance, source_value: str, slug_field: str = 'slug') -> str:
    """Build a unique slug for a model instance from source_value."""
    base_slug = slugify(source_value) or 'item'
    model_class = instance.__class__
    max_length = model_class._meta.get_field(slug_field).max_length
    candidate = base_slug[:max_length]
    counter = 1

    while model_class.objects.filter(**{slug_field: candidate}).exclude(pk=instance.pk).exists():
        suffix = f'-{counter}'
        candidate = f'{base_slug[: max_length - len(suffix)]}{suffix}'
        counter += 1
    return candidate


class Category(models.Model):
    """Product category used to organize the storefront catalog."""

    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    description = models.TextField(blank=True)
    image = models.ImageField(
        upload_to='categories/',
        blank=True,
        null=True,
        validators=IMAGE_VALIDATORS,
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'Categories'

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _generate_unique_slug(self, self.name)
        super().save(*args, **kwargs)


class Product(models.Model):
    """Sellable item in ShopSphere with pricing, stock, image, and rating."""

    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='products',
    )
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    sku = models.CharField(max_length=50, unique=True, blank=True, null=True)
    short_description = models.CharField(max_length=300, blank=True)
    description = models.TextField()
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    compare_at_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    stock = models.PositiveIntegerField(default=0)
    rating = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00')), MaxValueValidator(Decimal('5.00'))],
    )
    review_count = models.PositiveIntegerField(default=0)
    image = models.ImageField(
        upload_to='products/',
        blank=True,
        null=True,
        validators=IMAGE_VALIDATORS,
    )
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['is_active', 'category']),
            models.Index(fields=['price']),
            models.Index(fields=['-created_at']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gt=0),
                name='product_price_gt_zero',
            ),
            models.CheckConstraint(
                condition=Q(rating__gte=0) & Q(rating__lte=5),
                name='product_rating_between_0_and_5',
            ),
            models.CheckConstraint(
                condition=Q(compare_at_price__isnull=True) | Q(compare_at_price__gt=F('price')),
                name='product_compare_price_gt_price',
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_in_stock(self) -> bool:
        return self.stock > 0

    @property
    def discount_percentage(self) -> int:
        if self.compare_at_price and self.compare_at_price > self.price:
            discount = ((self.compare_at_price - self.price) / self.compare_at_price) * 100
            return int(round(discount))
        return 0

    def clean(self):
        super().clean()
        if self.sku == '':
            self.sku = None
        if self.compare_at_price is not None and self.price is not None:
            if self.compare_at_price <= self.price:
                raise ValidationError({
                    'compare_at_price': 'Compare-at price must be greater than the selling price.'
                })

    def save(self, *args, **kwargs):
        if self.sku == '':
            self.sku = None
        if not self.slug:
            self.slug = _generate_unique_slug(self, self.name)
        super().save(*args, **kwargs)


class ShippingAddress(models.Model):
    """Saved delivery address belonging to a registered customer."""

    phone_validator = RegexValidator(
        regex=r'^\+?[0-9\-\s()]{7,20}$',
        message='Enter a valid phone number (7-20 digits, spaces, +, -, or parentheses).',
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='shipping_addresses',
    )
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20, validators=[phone_validator])
    address_line_1 = models.CharField(max_length=255)
    address_line_2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    country = models.CharField(max_length=100)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'Shipping addresses'
        ordering = ['-is_default', '-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=Q(is_default=True),
                name='unique_default_shipping_address_per_user',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.full_name} — {self.address_line_1}, {self.city}'

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.is_default and self.user_id:
                ShippingAddress.objects.filter(user_id=self.user_id, is_default=True).exclude(
                    pk=self.pk
                ).update(is_default=False)
            super().save(*args, **kwargs)


class Cart(models.Model):
    """Shopping cart linked to an authenticated user or a guest session."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='cart',
    )
    session_key = models.CharField(max_length=40, null=True, blank=True, db_index=True)
    products = models.ManyToManyField(
        Product,
        through='CartItem',
        related_name='carts',
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(user__isnull=False) | (Q(session_key__isnull=False) & ~Q(session_key='')),
                name='cart_has_user_or_session',
            ),
            models.UniqueConstraint(
                fields=['session_key'],
                condition=Q(session_key__isnull=False),
                name='unique_cart_session_key',
            ),
        ]

    def __str__(self) -> str:
        if self.user_id:
            return f'Cart ({self.user.username})'
        return f'Guest Cart ({self.session_key})'

    def clean(self):
        super().clean()
        if self.session_key == '':
            self.session_key = None
        if not self.user_id and not self.session_key:
            raise ValidationError('A cart must belong to a user or have a session key.')

    @property
    def total_items(self) -> int:
        return sum(item.quantity for item in self.items.all())

    @property
    def subtotal(self) -> Decimal:
        return sum((item.line_total for item in self.items.select_related('product')), Decimal('0.00'))


class CartItem(models.Model):
    """Individual product line and quantity inside a shopping cart."""

    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='cart_items')
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-added_at']
        constraints = [
            models.UniqueConstraint(
                fields=['cart', 'product'],
                name='unique_product_per_cart',
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name='cart_item_quantity_gte_1',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.quantity} x {self.product.name}'

    @property
    def line_total(self) -> Decimal:
        return self.product.price * self.quantity

    def clean(self):
        super().clean()
        if self.product_id and self.quantity is not None:
            if not self.product.is_active:
                raise ValidationError({'product': 'This product is no longer available.'})
            if self.quantity > self.product.stock:
                raise ValidationError({
                    'quantity': f'Only {self.product.stock} unit(s) available in stock.'
                })


class Wishlist(models.Model):
    """Saved products list belonging to a registered customer."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='wishlist',
    )
    products = models.ManyToManyField(
        Product,
        through='WishlistItem',
        related_name='wishlists',
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f'Wishlist ({self.user.username})'


class WishlistItem(models.Model):
    """Link between a user's wishlist and a saved product."""

    wishlist = models.ForeignKey(Wishlist, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='wishlist_items')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-added_at']
        constraints = [
            models.UniqueConstraint(
                fields=['wishlist', 'product'],
                name='unique_product_per_wishlist',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.wishlist.user.username} — {self.product.name}'


class Order(models.Model):
    """Customer order with status tracking and a snapshot of shipping details."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        CONFIRMED = 'confirmed', 'Confirmed'
        PROCESSING = 'processing', 'Processing'
        SHIPPED = 'shipped', 'Shipped'
        DELIVERED = 'delivered', 'Delivered'
        CANCELLED = 'cancelled', 'Cancelled'

    class PaymentMethod(models.TextChoices):
        COD = 'cod', 'Cash on Delivery (COD)'

    class PaymentStatus(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PAID = 'paid', 'Paid'
        FAILED = 'failed', 'Failed'
        REFUNDED = 'refunded', 'Refunded'

    TRACKING_FLOW = (
        Status.PENDING,
        Status.CONFIRMED,
        Status.PROCESSING,
        Status.SHIPPED,
        Status.DELIVERED,
    )

    order_number = models.CharField(max_length=32, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='orders',
    )
    shipping_address = models.ForeignKey(
        ShippingAddress,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
    )
    shipping_full_name = models.CharField(max_length=150)
    shipping_phone = models.CharField(max_length=20)
    shipping_address_line_1 = models.CharField(max_length=255)
    shipping_address_line_2 = models.CharField(max_length=255, blank=True)
    shipping_city = models.CharField(max_length=100)
    shipping_state = models.CharField(max_length=100)
    shipping_postal_code = models.CharField(max_length=20)
    shipping_country = models.CharField(max_length=100)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    payment_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
        default=PaymentMethod.COD,
        db_index=True,
    )
    payment_status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.PENDING,
        db_index=True,
    )
    subtotal = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    shipping_cost = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    total_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=Q(subtotal__gte=0) & Q(shipping_cost__gte=0) & Q(total_amount__gte=0),
                name='order_amounts_non_negative',
            ),
        ]

    def __str__(self) -> str:
        return f'Order {self.order_number}'

    @property
    def is_cancelled(self) -> bool:
        return self.status == self.Status.CANCELLED

    @property
    def tracking_steps(self) -> list[dict]:
        """Return ordered progress steps for customer order tracking display."""
        current_idx = self.TRACKING_FLOW.index(self.status) if self.status in self.TRACKING_FLOW else -1
        steps = []
        for idx, step_status in enumerate(self.TRACKING_FLOW):
            steps.append({
                'value': step_status.value,
                'label': step_status.label,
                'is_completed': current_idx >= idx,
                'is_current': current_idx == idx,
            })
        return steps

    def _generate_order_number(self) -> str:
        date_part = timezone.now().strftime('%Y%m%d')
        while True:
            token = uuid.uuid4().hex[:6].upper()
            candidate = f'SS-{date_part}-{token}'
            if not Order.objects.filter(order_number=candidate).exists():
                return candidate

    def save(self, *args, **kwargs):
        if not self.order_number:
            self.order_number = self._generate_order_number()
        super().save(*args, **kwargs)


class OrderItem(models.Model):
    """Immutable snapshot of a product line purchased inside an Order."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='order_items')
    product_name = models.CharField(max_length=200)
    unit_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['order', 'product'],
                name='unique_product_per_order',
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1) & Q(unit_price__gt=0),
                name='order_item_valid_qty_and_price',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.quantity} x {self.product_name} ({self.order.order_number})'

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity
