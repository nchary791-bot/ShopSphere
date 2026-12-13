# ShopSphere — Django E-Commerce Web Application

**ShopSphere** is a full-stack e-commerce web application built with **Python**, **Django 6.1**, **SQLite**, **HTML5**, **CSS3**, **Bootstrap 5**, **JavaScript**, and **Pillow**. It provides a complete customer storefront (catalog search, filtering, sorting, cart, wishlist, shipping addresses, COD checkout, order history & tracking) alongside a staff operations dashboard and Django Admin integration.

---

## Key Features

### Customer Storefront
- **Homepage & Navigation:** Responsive Bootstrap 5 navbar with global search, category dropdown, live cart & wishlist badges, hero showcase, promotional banner, featured products, and latest arrivals.
- **Catalog Search, Filtering & Pagination:** Case-insensitive keyword search (`name`, `short_description`, `description`, `sku`, `category`), category filter, min/max INR (`₹`) price range validation, sorting (`newest`, `price_asc`, `price_desc`, `rating`), dismissible active filter chips, and filter-preserving pagination.
- **Product Details:** High-resolution product images (with local SVG fallback when unavailable), SKU, demonstration star ratings, discount badges, real-time stock status, quantity stepper, Add to Cart, Wishlist toggle, and related products.
- **Authentication & Account:** Built on Django's authentication framework with PBKDF2 password hashing, unique username/email validation, login with safe `next` redirects, POST-only CSRF-protected logout, and a protected My Account area.
- **Shopping Cart & Wishlist:** Guest session carts and authenticated user carts with automatic guest-cart merge upon login (`user_logged_in` signal), server-authoritative `Decimal` subtotal and free-shipping calculation (`₹750+` free shipping; `₹49` below threshold), stock checks, and authenticated Wishlist with "Move to Cart".
- **Shipping Addresses, COD Checkout & Order Tracking:** Full CRUD shipping address book with automatic single-default management, Cash on Delivery (COD) checkout inside `transaction.atomic()`, duplicate submission prevention (`checkout_token`), immutable `Order` / `OrderItem` snapshots, atomic stock reduction, order confirmation, order history (`/orders/`), and status tracking (`Pending → Confirmed → Processing → Shipped → Delivered` or `Cancelled`).

### Staff Operations & Admin
- **Staff Dashboard (`/dashboard/`):** SQL-aggregated KPIs, COD-aware separation of non-cancelled order totals vs. collected paid revenue, daily/monthly sales tables (`TruncDate`/`TruncMonth`), best-selling products, recent orders, and low-stock alerts (`<= 5` units).
- **Inventory, Customer & Order Management:** Filterable inventory table with inline stock updates, customer directory & order history (never exposing password hashes), order status transition validation (blocking invalid transitions and restoring stock once on cancellation), and enhanced Django Admin (`/admin/`) with bulk actions.

---

## Technology Stack

- **Backend:** Python 3.14, Django 6.1.4, SQLite
- **Image Processing:** Pillow 13.0.0
- **Frontend:** Django Templates, HTML5, CSS3, Bootstrap 5.3.3, Bootstrap Icons 1.11.3, Vanilla JavaScript

---

## Project Structure

```text
ShopSphere/
├── config/
│   ├── settings.py          # Environment-driven settings & production security config
│   ├── urls.py              # Root URL configuration (admin/, store/, dev media)
│   ├── asgi.py
│   └── wsgi.py
├── store/
│   ├── management/commands/
│   │   └── seed_products.py # Idempotent command seeding 25 INR sample products & CC images
│   ├── migrations/          # Database schema migrations
│   ├── templatetags/
│   │   └── store_extras.py  # Filter-preserving pagination & star rating helpers
│   ├── admin.py             # Django Admin registrations, filters, & bulk actions
│   ├── analytics.py         # SQL aggregation queries for staff dashboard
│   ├── apps.py              # AppConfig registering signals
│   ├── cart.py              # Cart operations, shipping math, & guest merge
│   ├── context_processors.py# Global nav categories, cart count, & wishlist IDs
│   ├── dashboard_views.py   # Staff-only dashboard, inventory, customer, & order views
│   ├── forms.py             # Auth & ShippingAddress forms
│   ├── models.py            # Category, Product, ShippingAddress, Cart, Wishlist, Order models
│   ├── orders.py            # Transactional COD checkout & status transition logic
│   ├── signals.py           # Guest cart merge on user_logged_in
│   ├── tests.py             # Automated test suite
│   ├── urls.py              # Storefront, account, checkout, & dashboard routes
│   └── views.py             # Customer-facing storefront, auth, cart, wishlist, & order views
├── templates/
│   ├── base.html
│   ├── 403.html / 404.html / 500.html
│   ├── includes/
│   └── store/               # Storefront, auth, addresses, orders, & admin_dashboard templates
├── static/
│   ├── css/style.css
│   ├── js/main.js
│   └── images/product-placeholder.svg
├── media/products/          # Uploaded & seeded product images
├── .env.example             # Environment variable template
├── requirements.txt
└── manage.py
```

---

## Local Setup & Running

1. **Activate the existing virtual environment** (Windows PowerShell):
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```
   *(If setting up fresh on another machine: `python -m venv venv`, activate it, and run `pip install -r requirements.txt`.)*

2. **Configure environment variables:**
   Copy `.env.example` to `.env` and set a strong `DJANGO_SECRET_KEY`:
   ```powershell
   Copy-Item .env.example .env
   ```

3. **Apply database migrations:**
   ```powershell
   python manage.py migrate
   ```

4. **Populate sample products (optional, idempotent):**
   ```powershell
   python manage.py seed_products
   ```
   *(Adds/updates 25 INR sample products across `Electronics`, `Clothing`, `Shoes`, `Accessories`, and `Home & Living` with verified local images in `media/products/`. Sample ratings and review counts are demonstration catalog data.)*

5. **Create an admin superuser:**
   ```powershell
   python manage.py createsuperuser
   ```

6. **Run the development server:**
   ```powershell
   python manage.py runserver
   ```
   - Storefront: `http://127.0.0.1:8000/`
   - Staff Dashboard: `http://127.0.0.1:8000/dashboard/`
   - Django Admin: `http://127.0.0.1:8000/admin/`

---

## Testing & Verification

Run Django system checks and the automated test suite:

```powershell
python manage.py check
python manage.py test -v 2
```

---

## Production Deployment Checklist

When deploying ShopSphere (`DJANGO_DEBUG=False`):
1. Set `DJANGO_DEBUG=False`, a unique high-entropy `DJANGO_SECRET_KEY`, and your production domains in `DJANGO_ALLOWED_HOSTS`.
2. Configure SMTP variables (`DJANGO_EMAIL_HOST`, `DJANGO_EMAIL_PORT`, `DJANGO_EMAIL_USE_TLS`, `DJANGO_EMAIL_HOST_USER`, `DJANGO_EMAIL_HOST_PASSWORD`).
3. Keep HTTPS enabled (`DJANGO_SECURE_SSL_REDIRECT=True`, `SESSION_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`, and HSTS headers activate automatically when `DEBUG=False`).
4. Collect static assets with `python manage.py collectstatic --noinput` and serve `staticfiles/` and `media/` through your web server or object storage behind a WSGI/ASGI server (e.g., Gunicorn/Waitress behind Nginx).
5. Verify deployment readiness:
   ```powershell
   $env:DJANGO_DEBUG='False'; python manage.py check --deploy
   ```
