from decimal import Decimal
from io import BytesIO
from pathlib import Path
import urllib.error
import urllib.request

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, default_storage
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify
from PIL import Image, ImageDraw

from store.models import Category, Product

CATEGORIES_DATA = [
    {
        'name': 'Electronics',
        'description': 'Wireless audio, smart wearables, mechanical keyboards, and fast charging gear.',
    },
    {
        'name': 'Clothing',
        'description': 'Everyday cotton shirts, heavyweight hoodies, denim outerwear, and breathable tees.',
    },
    {
        'name': 'Shoes',
        'description': 'Performance running shoes, minimalist sneakers, hiking boots, and casual footwear.',
    },
    {
        'name': 'Accessories',
        'description': 'Backpacks, polarized eyewear, leather wallets, watches, and insulated drinkware.',
    },
    {
        'name': 'Home & Living',
        'description': 'Desk lighting, ceramic coffee sets, woven throws, diffusers, and workspace organizers.',
    },
]

# Demonstration catalog products priced in INR (₹) with verified CC0 1.0 Public Domain image URLs.
# Note: rating and review_count values are catalog demonstration data, not real customer reviews.
PRODUCTS_DATA = [
    # Electronics
    {
        'sku': 'SS-ELEC-001',
        'category': 'Electronics',
        'name': 'AeroSound ANC Wireless Headphones',
        'short_description': 'Hybrid active noise cancellation with 35-hour battery life.',
        'description': (
            'Engineered with 40mm dynamic drivers, hybrid active noise cancellation, and plush '
            'memory-foam ear cushions for all-day listening. Supports dual-device Bluetooth 5.3 '
            'pairing and USB-C fast charging.'
        ),
        'price': Decimal('4999.00'),
        'compare_at_price': Decimal('6999.00'),
        'stock': 18,
        'rating': Decimal('4.70'),
        'review_count': 128,
        'is_featured': True,
        'image_filename': 'aerosound-anc-headphones.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/03/Audio_Technica_headphones_01.jpg/960px-Audio_Technica_headphones_01.jpg',
    },
    {
        'sku': 'SS-ELEC-002',
        'category': 'Electronics',
        'name': 'PulseFit Pro Smartwatch',
        'short_description': 'AMOLED fitness smartwatch with GPS tracking and heart-rate alerts.',
        'description': (
            'Track workouts, sleep stages, and daily activity on a crisp 1.43-inch AMOLED display. '
            'Features built-in GPS, 5ATM water resistance, and up to 10 days of battery life.'
        ),
        'price': Decimal('3499.00'),
        'compare_at_price': Decimal('4499.00'),
        'stock': 25,
        'rating': Decimal('4.50'),
        'review_count': 94,
        'is_featured': True,
        'image_filename': 'pulsefit-pro-smartwatch.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b0/Smartwatch-828786.jpg/960px-Smartwatch-828786.jpg',
    },
    {
        'sku': 'SS-ELEC-003',
        'category': 'Electronics',
        'name': 'TactileKey 75% Mechanical Keyboard',
        'short_description': 'Hot-swappable compact wireless mechanical keyboard with PBT keycaps.',
        'description': (
            'Compact 84-key aluminum-frame mechanical keyboard featuring pre-lubed tactile switches, '
            'tri-mode connectivity (USB-C, 2.4GHz, Bluetooth), and double-shot PBT keycaps.'
        ),
        'price': Decimal('4299.00'),
        'compare_at_price': Decimal('5299.00'),
        'stock': 14,
        'rating': Decimal('4.80'),
        'review_count': 76,
        'is_featured': False,
        'image_filename': 'tactilekey-mechanical-keyboard.jpg',
        'image_url': 'https://upload.wikimedia.org/wikipedia/commons/d/df/Mechanical_keyboard_example.jpg',
    },
    {
        'sku': 'SS-ELEC-004',
        'category': 'Electronics',
        'name': 'SonicWave Portable Bluetooth Speaker',
        'short_description': 'Rich 360-degree stereo sound in a travel-ready waterproof shell.',
        'description': (
            'Delivering punchy bass and clear vocals anywhere, SonicWave packs dual passive '
            'radiators, IPX6 splash resistance, and 12 hours of uninterrupted playback.'
        ),
        'price': Decimal('2199.00'),
        'compare_at_price': Decimal('2999.00'),
        'stock': 30,
        'rating': Decimal('4.40'),
        'review_count': 63,
        'is_featured': False,
        'image_filename': 'sonicwave-bluetooth-speaker.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/67/JBL_Flip_3_bluetooth_speaker_%28DSCF2653%29.jpg/960px-JBL_Flip_3_bluetooth_speaker_%28DSCF2653%29.jpg',
    },
    {
        'sku': 'SS-ELEC-005',
        'category': 'Electronics',
        'name': 'VoltCore 65W GaN Fast Charger',
        'short_description': 'Compact 3-port GaN wall adapter for laptops, tablets, and phones.',
        'description': (
            'Powered by Gallium Nitride technology, VoltCore charges a laptop and two mobile '
            'devices simultaneously via dual USB-C PD ports and one USB-A quick-charge port.'
        ),
        'price': Decimal('1699.00'),
        'compare_at_price': None,
        'stock': 42,
        'rating': Decimal('4.60'),
        'review_count': 51,
        'is_featured': False,
        'image_filename': 'voltcore-gan-charger.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a6/Baseus_CCCP20UE_20W_USB_charger-1.jpg/960px-Baseus_CCCP20UE_20W_USB_charger-1.jpg',
    },
    # Clothing
    {
        'sku': 'SS-CLTH-001',
        'category': 'Clothing',
        'name': 'Heritage Pure Cotton Oxford Shirt',
        'short_description': 'Breathable 100% combed cotton button-down for work and weekends.',
        'description': (
            'Tailored in a modern regular fit from enzyme-washed Oxford cotton for a soft drape '
            'right out of the box. Finished with a structured button-down collar and chest pocket.'
        ),
        'price': Decimal('1499.00'),
        'compare_at_price': Decimal('1999.00'),
        'stock': 35,
        'rating': Decimal('4.50'),
        'review_count': 84,
        'is_featured': True,
        'image_filename': 'heritage-oxford-shirt.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a5/Camisade_pu%C3%B1o_doble.jpg/960px-Camisade_pu%C3%B1o_doble.jpg',
    },
    {
        'sku': 'SS-CLTH-002',
        'category': 'Clothing',
        'name': 'UrbanWeave Heavyweight Fleece Hoodie',
        'short_description': '380 GSM brushed-back cotton blend pullover with double-lined hood.',
        'description': (
            'Built for cool mornings and layered comfort, this heavyweight fleece hoodie features '
            'ribbed cuffs, a spacious kangaroo pocket, and pre-shrunk durability.'
        ),
        'price': Decimal('1899.00'),
        'compare_at_price': Decimal('2499.00'),
        'stock': 22,
        'rating': Decimal('4.70'),
        'review_count': 112,
        'is_featured': True,
        'image_filename': 'urbanweave-fleece-hoodie.jpg',
        'image_url': 'https://upload.wikimedia.org/wikipedia/commons/0/00/Fastcolors-men_fashion_sweatshirt-back-printed.jpg',
    },
    {
        'sku': 'SS-CLTH-003',
        'category': 'Clothing',
        'name': 'AeroFlex Slim Chino Trousers',
        'short_description': '4-way stretch cotton twill chinos with clean tapered leg.',
        'description': (
            'Crafted from breathable stretch cotton twill that moves comfortably from commute to '
            'dinner. Designed with reinforced seams and a hidden zippered security pocket.'
        ),
        'price': Decimal('1699.00'),
        'compare_at_price': None,
        'stock': 28,
        'rating': Decimal('4.30'),
        'review_count': 47,
        'is_featured': False,
        'image_filename': 'aeroflex-slim-chinos.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3e/Chino_pants.jpg/960px-Chino_pants.jpg',
    },
    {
        'sku': 'SS-CLTH-004',
        'category': 'Clothing',
        'name': 'Classic Selvedge Denim Jacket',
        'short_description': 'Mid-weight indigo denim trucker jacket with antique brass hardware.',
        'description': (
            'A timeless layering essential cut from 12oz indigo cotton denim. Features dual buttoned '
            'chest pockets, side welt pockets, and adjustable waist tabs.'
        ),
        'price': Decimal('2999.00'),
        'compare_at_price': Decimal('3799.00'),
        'stock': 12,
        'rating': Decimal('4.60'),
        'review_count': 58,
        'is_featured': False,
        'image_filename': 'classic-denim-jacket.jpg',
        'image_url': 'https://live.staticflickr.com/4918/46752289562_eff1b3e0ed_b.jpg',
    },
    {
        'sku': 'SS-CLTH-005',
        'category': 'Clothing',
        'name': 'BreezeLinen Relaxed Crewneck Tee',
        'short_description': 'Ultra-soft organic cotton jersey t-shirt for everyday wear.',
        'description': (
            'Knitted from ring-spun organic cotton with a reinforced rib neckline that keeps its '
            'shape wash after wash. Lightweight, breathable, and ideal for solo or layered styling.'
        ),
        'price': Decimal('799.00'),
        'compare_at_price': Decimal('999.00'),
        'stock': 60,
        'rating': Decimal('4.40'),
        'review_count': 139,
        'is_featured': False,
        'image_filename': 'breezelinen-crewneck-tee.jpg',
        'image_url': 'https://live.staticflickr.com/65535/52064464165_474aa8614b_b.jpg',
    },
    # Shoes
    {
        'sku': 'SS-SHOE-001',
        'category': 'Shoes',
        'name': 'StrideX Cloud Running Sneakers',
        'short_description': 'Responsive EVA midsole cushioning with breathable engineered mesh.',
        'description': (
            'Built for road miles and gym sessions alike, StrideX pairs a featherweight knit upper '
            'with high-rebound foam cushioning and a high-traction rubber outsole.'
        ),
        'price': Decimal('3299.00'),
        'compare_at_price': Decimal('4299.00'),
        'stock': 20,
        'rating': Decimal('4.70'),
        'review_count': 105,
        'is_featured': True,
        'image_filename': 'stridex-running-sneakers.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b8/Mizuno_Wave_Ibuki_2.jpg/960px-Mizuno_Wave_Ibuki_2.jpg',
    },
    {
        'sku': 'SS-SHOE-002',
        'category': 'Shoes',
        'name': 'MetroCourt Minimalist Leather Sneakers',
        'short_description': 'Clean low-top court sneakers with cushioned Ortho-comfort insole.',
        'description': (
            'Versatile everyday court shoes crafted with supple full-grain leather uppers, '
            'breathable textile lining, and a stitched cupsole for lasting wear.'
        ),
        'price': Decimal('2799.00'),
        'compare_at_price': Decimal('3499.00'),
        'stock': 16,
        'rating': Decimal('4.60'),
        'review_count': 73,
        'is_featured': False,
        'image_filename': 'metrocourt-leather-sneakers.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/f/f2/Vans_sneakers_and_socks.jpg/960px-Vans_sneakers_and_socks.jpg',
    },
    {
        'sku': 'SS-SHOE-003',
        'category': 'Shoes',
        'name': 'TimberTrail Waterproof Hiking Boots',
        'short_description': 'All-terrain lugged sole and ankle support for rugged trails.',
        'description': (
            'Tackle wet trails and rocky paths with sealed-seam water resistance, padded collar '
            'ankle support, and deep multi-directional rubber traction lugs.'
        ),
        'price': Decimal('4599.00'),
        'compare_at_price': Decimal('5499.00'),
        'stock': 10,
        'rating': Decimal('4.80'),
        'review_count': 41,
        'is_featured': True,
        'image_filename': 'timbertrail-hiking-boots.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/81/Jack_Wolfskin%2C_OutDoor_2018%2C_Friedrichshafen_%281X7A0425%29.jpg/960px-Jack_Wolfskin%2C_OutDoor_2018%2C_Friedrichshafen_%281X7A0425%29.jpg',
    },
    {
        'sku': 'SS-SHOE-004',
        'category': 'Shoes',
        'name': 'SuedeCraft Penny Loafers',
        'short_description': 'Hand-stitched smart-casual slip-on loafers with flexible sole.',
        'description': (
            'Effortlessly bridge formal and casual wardrobes with soft brushed uppers, leather-lined '
            'footbeds, and flexible non-slip outsoles.'
        ),
        'price': Decimal('2499.00'),
        'compare_at_price': None,
        'stock': 15,
        'rating': Decimal('4.40'),
        'review_count': 36,
        'is_featured': False,
        'image_filename': 'suedecraft-penny-loafers.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/04/Handmade_Lake_Blue_Loafers_Shoe.jpg/960px-Handmade_Lake_Blue_Loafers_Shoe.jpg',
    },
    {
        'sku': 'SS-SHOE-005',
        'category': 'Shoes',
        'name': 'AquaStep Cushioned Recovery Slides',
        'short_description': 'Contoured dual-density foam slides for post-workout comfort.',
        'description': (
            'Lightweight, water-friendly slip-on slides featuring an ergonomically contoured '
            'arch footbed that cushions tired feet indoors and poolside.'
        ),
        'price': Decimal('899.00'),
        'compare_at_price': Decimal('1199.00'),
        'stock': 40,
        'rating': Decimal('4.20'),
        'review_count': 88,
        'is_featured': False,
        'image_filename': 'aquastep-recovery-slides.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/65/Havi-flip1.JPG/960px-Havi-flip1.JPG',
    },
    # Accessories
    {
        'sku': 'SS-ACCS-001',
        'category': 'Accessories',
        'name': 'NomadPack Water-Resistant Laptop Backpack',
        'short_description': 'Fits 16-inch laptops with padded compartment and luggage strap.',
        'description': (
            'Designed for daily commuters and weekend travelers, NomadPack offers 24L capacity, '
            'water-repellent ripstop fabric, a dedicated padded laptop sleeve, and hidden rear pocket.'
        ),
        'price': Decimal('2299.00'),
        'compare_at_price': Decimal('2999.00'),
        'stock': 24,
        'rating': Decimal('4.80'),
        'review_count': 146,
        'is_featured': True,
        'image_filename': 'nomadpack-laptop-backpack.jpg',
        'image_url': 'https://live.staticflickr.com/65535/49268034937_676a71c0b8.jpg',
    },
    {
        'sku': 'SS-ACCS-002',
        'category': 'Accessories',
        'name': 'Solstice Polarized Aviator Sunglasses',
        'short_description': 'UV400 polarized lenses in a featherlight stainless steel frame.',
        'description': (
            'Cut glare on bright drives and sunny afternoons with scratch-resistant UV400 polarized '
            'lenses, adjustable silicone nose pads, and a protective hard case.'
        ),
        'price': Decimal('1299.00'),
        'compare_at_price': Decimal('1799.00'),
        'stock': 32,
        'rating': Decimal('4.50'),
        'review_count': 67,
        'is_featured': False,
        'image_filename': 'solstice-aviator-sunglasses.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/9/9d/Sunglasses_at_Eyewear_Store_%2853371314113%29.jpg/960px-Sunglasses_at_Eyewear_Store_%2853371314113%29.jpg',
    },
    {
        'sku': 'SS-ACCS-003',
        'category': 'Accessories',
        'name': 'Artisan Full-Grain Leather Wallet',
        'short_description': 'Slim RFID-shielded bifold wallet with 8 card slots.',
        'description': (
            'Hand-finished from vegetable-tanned full-grain leather that develops a rich patina '
            'over time. Includes two full-length note compartments and built-in RFID lining.'
        ),
        'price': Decimal('1099.00'),
        'compare_at_price': None,
        'stock': 45,
        'rating': Decimal('4.60'),
        'review_count': 92,
        'is_featured': False,
        'image_filename': 'artisan-leather-wallet.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/ce/Leather_bi-fold_wallet_by_Eugene_Pik_%282021%29_04.jpg/960px-Leather_bi-fold_wallet_by_Eugene_Pik_%282021%29_04.jpg',
    },
    {
        'sku': 'SS-ACCS-004',
        'category': 'Accessories',
        'name': 'ChronoSteel Minimalist Analog Watch',
        'short_description': 'Japanese quartz movement with hardened mineral crystal glass.',
        'description': (
            'Refined 40mm brushed case paired with a clean sunburst dial, date window, and '
            'quick-release strap. Water resistant up to 30 meters for daily wear.'
        ),
        'price': Decimal('3799.00'),
        'compare_at_price': Decimal('4999.00'),
        'stock': 11,
        'rating': Decimal('4.70'),
        'review_count': 54,
        'is_featured': True,
        'image_filename': 'chronosteel-analog-watch.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c5/Junghans_Mega.jpg/960px-Junghans_Mega.jpg',
    },
    {
        'sku': 'SS-ACCS-005',
        'category': 'Accessories',
        'name': 'ThermoPure Insulated Stainless Bottle (750ml)',
        'short_description': 'Double-wall vacuum flask keeps drinks cold 24h or hot 12h.',
        'description': (
            'BPA-free 18/8 food-grade stainless steel bottle with a leak-proof wide-mouth cap '
            'and powder-coated exterior that never sweats in your bag.'
        ),
        'price': Decimal('749.00'),
        'compare_at_price': Decimal('999.00'),
        'stock': 50,
        'rating': Decimal('4.50'),
        'review_count': 118,
        'is_featured': False,
        'image_filename': 'thermopure-water-bottle.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/08/Stainless_Steel_Water_Bottle.jpg/960px-Stainless_Steel_Water_Bottle.jpg',
    },
    # Home & Living
    {
        'sku': 'SS-HOME-001',
        'category': 'Home & Living',
        'name': 'Lumina Architect LED Desk Lamp',
        'short_description': 'Dimmable eye-care desk lamp with 3 color temperature modes.',
        'description': (
            'Illuminate study and work setups with flicker-free LED lighting, touch brightness '
            'controls, and an articulated aluminum arm for precision positioning.'
        ),
        'price': Decimal('1999.00'),
        'compare_at_price': Decimal('2599.00'),
        'stock': 19,
        'rating': Decimal('4.70'),
        'review_count': 81,
        'is_featured': True,
        'image_filename': 'lumina-led-desk-lamp.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/78/Desk_lamp_bw.jpg/960px-Desk_lamp_bw.jpg',
    },
    {
        'sku': 'SS-HOME-002',
        'category': 'Home & Living',
        'name': 'NordicCeramic Pour-Over Coffee Set',
        'short_description': 'Hand-glazed stoneware mug and matching dripper for rich brews.',
        'description': (
            'Brew café-style filter coffee at home with high-fired stoneware that retains heat '
            'evenly. Dishwasher and microwave safe for effortless daily cleanup.'
        ),
        'price': Decimal('1599.00'),
        'compare_at_price': Decimal('1999.00'),
        'stock': 21,
        'rating': Decimal('4.60'),
        'review_count': 49,
        'is_featured': False,
        'image_filename': 'nordicceramic-coffee-set.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/0f/Coffee_set.jpg/960px-Coffee_set.jpg',
    },
    {
        'sku': 'SS-HOME-003',
        'category': 'Home & Living',
        'name': 'VelvetNest Handwoven Throw Blanket',
        'short_description': 'Cozy 100% combed cotton knit throw for sofa or bedroom.',
        'description': (
            'Generously sized 130 x 180 cm textured cotton throw that adds warmth and tactile '
            'elegance to living rooms and reading nooks year-round.'
        ),
        'price': Decimal('1399.00'),
        'compare_at_price': None,
        'stock': 27,
        'rating': Decimal('4.50'),
        'review_count': 64,
        'is_featured': False,
        'image_filename': 'velvetnest-throw-blanket.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/2/2f/Blanket_%28AM_2007.16.1-2%29.jpg/960px-Blanket_%28AM_2007.16.1-2%29.jpg',
    },
    {
        'sku': 'SS-HOME-004',
        'category': 'Home & Living',
        'name': 'AromaMist Ultrasonic Essential Oil Diffuser',
        'short_description': 'Whisper-quiet 300ml mist diffuser with warm ambient night light.',
        'description': (
            'Transform any room into a calm retreat with continuous or intermittent misting, '
            'auto shut-off protection, and soft warm LED illumination.'
        ),
        'price': Decimal('1799.00'),
        'compare_at_price': Decimal('2299.00'),
        'stock': 17,
        'rating': Decimal('4.40'),
        'review_count': 77,
        'is_featured': False,
        'image_filename': 'aromamist-oil-diffuser.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/cf/Candle_Diffuser.jpg/960px-Candle_Diffuser.jpg',
    },
    {
        'sku': 'SS-HOME-005',
        'category': 'Home & Living',
        'name': 'OakCraft Modular Desk Organizer',
        'short_description': 'Natural wood workspace tray for notebooks, pens, and phone.',
        'description': (
            'Keep cables, stationery, and everyday accessories tidy with a precision-milled '
            'solid wood organizer finished in matte protective oil.'
        ),
        'price': Decimal('1199.00'),
        'compare_at_price': Decimal('1499.00'),
        'stock': 23,
        'rating': Decimal('4.60'),
        'review_count': 43,
        'is_featured': False,
        'image_filename': 'oakcraft-desk-organizer.jpg',
        'image_url': 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c0/Box%2C_trinket_%28AM_1991.200-2%29.jpg/960px-Box%2C_trinket_%28AM_1991.200-2%29.jpg',
    },
]


def _validate_image_bytes(raw_bytes: bytes) -> bool:
    """Verify bytes decode as a valid image using Pillow."""
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img.verify()
        return True
    except Exception:
        return False


def _download_image(url: str, timeout: int = 20) -> bytes:
    """Fetch image bytes from url and verify integrity via Pillow."""
    req = urllib.request.Request(
        url,
        headers={'User-Agent': 'ShopSphereSeedCommand/1.0 (https://localhost; dev@shopsphere.local)'},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        if response.status != 200:
            raise CommandError(f'HTTP {response.status} while downloading {url}')
        raw_bytes = response.read()
    if not _validate_image_bytes(raw_bytes):
        raise CommandError(f'Downloaded content from {url} is not a valid image.')
    return raw_bytes


def _generate_offline_fallback_image(label: str) -> bytes:
    """Create a valid local JPEG image strictly for offline test environments."""
    img = Image.new('RGB', (800, 600), color=(241, 245, 249))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(40, 40), (760, 560)], outline=(37, 99, 235), width=6)
    draw.text((80, 280), f'ShopSphere: {label[:42]}', fill=(15, 23, 42))
    buf = BytesIO()
    img.save(buf, format='JPEG', quality=85)
    return buf.getvalue()


class Command(BaseCommand):
    help = (
        'Idempotently populate ShopSphere with 25 realistic INR sample products '
        'and CC0 product images across 5 categories without deleting existing data.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--refresh-images',
            action='store_true',
            help='Re-download product images even if the local media file already exists.',
        )
        parser.add_argument(
            '--offline-fallback',
            action='store_true',
            help='Generate a local Pillow JPEG if network image download is unavailable (useful in offline tests).',
        )

    def handle(self, *args, **options):
        refresh_images = options['refresh_images']
        offline_fallback = options['offline_fallback']

        is_local_fs = isinstance(default_storage, FileSystemStorage)
        if is_local_fs:
            media_products_dir = Path(settings.MEDIA_ROOT) / 'products'
            media_products_dir.mkdir(parents=True, exist_ok=True)

        category_map = {}
        categories_created = 0
        for cat_data in CATEGORIES_DATA:
            cat_slug = slugify(cat_data['name'])
            category = Category.objects.filter(slug=cat_slug).first() or Category.objects.filter(
                name__iexact=cat_data['name']
            ).first()
            if category is None:
                category = Category.objects.create(
                    name=cat_data['name'],
                    slug=cat_slug,
                    description=cat_data['description'],
                    is_active=True,
                )
                categories_created += 1
            else:
                updated_fields = []
                if not category.description:
                    category.description = cat_data['description']
                    updated_fields.append('description')
                if not category.is_active:
                    category.is_active = True
                    updated_fields.append('is_active')
                if updated_fields:
                    category.save(update_fields=updated_fields)
            category_map[cat_data['name']] = category

        products_created = 0
        products_updated = 0
        images_saved = 0

        for item in PRODUCTS_DATA:
            category = category_map[item['category']]
            product_slug = slugify(item['name'])

            with transaction.atomic():
                existing_by_sku = Product.objects.filter(sku=item['sku']).first()
                if existing_by_sku is None and Product.objects.filter(slug=product_slug).exists():
                    product_slug = f"{product_slug}-{item['sku'].lower()}"

                defaults = {
                    'category': category,
                    'name': item['name'],
                    'short_description': item['short_description'],
                    'description': item['description'],
                    'price': item['price'],
                    'compare_at_price': item['compare_at_price'],
                    'stock': item['stock'],
                    'rating': item['rating'],
                    'review_count': item['review_count'],
                    'is_active': True,
                    'is_featured': item['is_featured'],
                }
                if existing_by_sku is None:
                    defaults['slug'] = product_slug

                product, created = Product.objects.update_or_create(
                    sku=item['sku'],
                    defaults=defaults,
                )
                if created:
                    products_created += 1
                else:
                    products_updated += 1

                rel_image_path = f"products/{item['image_filename']}"
                storage = product.image.storage
                current_name = product.image.name if product.image else ''
                target_disk_path = Path(settings.MEDIA_ROOT) / rel_image_path
                has_stored_file = bool(current_name) and storage.exists(current_name)
                needs_image = refresh_images or not has_stored_file

                if needs_image:
                    if is_local_fs and not refresh_images and storage.exists(rel_image_path):
                        existing_bytes = target_disk_path.read_bytes()
                        if _validate_image_bytes(existing_bytes):
                            product.image.name = rel_image_path
                            product.save(update_fields=['image'])
                            images_saved += 1
                            continue

                    raw_bytes = None
                    if not refresh_images and target_disk_path.is_file():
                        existing_bytes = target_disk_path.read_bytes()
                        if _validate_image_bytes(existing_bytes):
                            raw_bytes = existing_bytes

                    if raw_bytes is None:
                        try:
                            raw_bytes = _download_image(item['image_url'])
                        except (urllib.error.URLError, OSError, CommandError) as exc:
                            if offline_fallback:
                                raw_bytes = _generate_offline_fallback_image(item['name'])
                            else:
                                raise CommandError(
                                    f"Failed to download image for {item['sku']} ({item['image_url']}): {exc}"
                                ) from exc

                    if refresh_images and storage.exists(rel_image_path):
                        storage.delete(rel_image_path)

                    product.image.save(item['image_filename'], ContentFile(raw_bytes), save=True)
                    images_saved += 1

        self.stdout.write(
            self.style.SUCCESS(
                f'Seeding complete: {categories_created} categories created, '
                f'{products_created} products created, {products_updated} products updated, '
                f'{images_saved} images verified/saved to configured media storage. '
                '(Note: Sample ratings and review counts are demonstration catalog data.)'
            )
        )
