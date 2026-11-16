import os
import shutil
import io
import re
import json
import random
import sqlite3
import jdatetime
from datetime import datetime, timedelta
import time
import base64
import gzip
import mimetypes
from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response
from sqlalchemy import func, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import selectinload, joinedload

from models import (
    db, Tenant, Shop, Category, User, Settings, Customer, BankAccount,
    InventoryItem, StockLog, StockTransfer,
    Invoice, InvoiceItem, Cheque, SalarySlip,
    PettyCashDeposit, Expense, AuditLog, ProductCatalog,
    CustomWorkshopOrder, PurchaseInvoice, DailyShiftReport,
    VanityCabinetModel, VanityProductionLog, VanityWorkshopStage
)
from helpers import (
    PERSIAN_MONTHS, DEFAULT_CATEGORIES, RETURN_REASONS,
    get_current_shamsi, log_activity, record_stock_change,
    calculate_seller_exact_stats, get_or_create_customer,
    parse_smart_invoice_text, get_inventory_ai_insights,
    safe_int, safe_float, normalize_persian_text, calculate_store_financial_summary,
    send_invoice_sms, build_catalog_search_filter, get_persian_word_variants,
    ai_scan_paper_invoice,
    ai_business_copilot, ai_suggest_cross_sell, ai_extract_product_from_box,
    ai_customer_credit_risk, ai_audit_store_anomalies
)
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill

# مسیر هوشمند قالب‌ها: هم پشتیبانی از پوشه templates و هم فایل‌های کنار app.py
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
templates_dir = os.path.join(BASE_DIR, 'templates')
if not os.path.exists(templates_dir) or not os.path.exists(os.path.join(templates_dir, 'login.html')):
    templates_dir = BASE_DIR

app = Flask(__name__, template_folder=templates_dir)
app.secret_key = os.environ.get('SECRET_KEY', 'tahmasebi-mega-erp-v14-permanent-secure-2026')
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['MAX_CONTENT_LENGTH'] = 25 * 1024 * 1024  # 25MB - برای آپلود عکس پرسنلی و تصاویر فاکتورهای دفتری

# رمز نجات مدیریت
MASTER_ADMIN_PASSWORD = os.environ.get('MASTER_ADMIN_PASSWORD', 'king68abolfazl@68')

# ==================== مسیر دیتابیس سازگار با دیسک دائمی لیارا، Railway و محلی ====================
LIARA_VOLUME = os.environ.get('LIARA_VOLUME_PATH', '')
RAILWAY_VOLUME = os.environ.get('RAILWAY_VOLUME_MOUNT_PATH', '')
CUSTOM_DATA_DIR = os.environ.get('DATA_DIR', '')

DATA_DIR = os.path.join(app.root_path, 'instance')

# بررسی دیسک در مسیرهای ابری (لیارا یا ریلوی) با تست دقیق دسترسی نوشتن
target_volume = LIARA_VOLUME or RAILWAY_VOLUME or CUSTOM_DATA_DIR
if not target_volume and os.path.isdir('/data'):
    target_volume = '/data'

DATA_DIR = os.path.join(app.root_path, 'instance')

if target_volume:
    try:
        os.makedirs(target_volume, exist_ok=True)
        # تست واقعی ایجاد فایل دیتابیس آزمایشی
        test_file = os.path.join(target_volume, '.sqlite_write_test')
        with open(test_file, 'w') as f:
            f.write('ok')
        if os.path.exists(test_file):
            os.remove(test_file)
            DATA_DIR = target_volume
    except Exception as e:
        app.logger.warning(f"Could not write to volume ({target_volume}): {e}. Using fallback instance directory.")

os.makedirs(DATA_DIR, exist_ok=True)
AVATARS_DIR = os.path.join(DATA_DIR, 'uploads', 'avatars')
os.makedirs(AVATARS_DIR, exist_ok=True)
STATIC_AVATARS_DIR = os.path.join(app.root_path, 'static', 'uploads', 'avatars')
os.makedirs(STATIC_AVATARS_DIR, exist_ok=True)
INVOICES_DIR = os.path.join(DATA_DIR, 'uploads', 'invoices')
os.makedirs(INVOICES_DIR, exist_ok=True)
STATIC_INVOICES_DIR = os.path.join(app.root_path, 'static', 'uploads', 'invoices')
os.makedirs(STATIC_INVOICES_DIR, exist_ok=True)

# نرمال‌سازی مسیر برای SQLite در لینوکس و ویندوز
db_file_abs = os.path.abspath(os.path.join(DATA_DIR, 'tahmasebi_store_persistent.db'))
db_path = db_file_abs
# در لینوکس اگر مسیر با / شروع شود، ۳ اسلش دیگر لازم است تا بشود sqlite:////path
if db_file_abs.startswith('/'):
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_file_abs}'
else:
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_file_abs.replace(os.sep, "/")}'

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'connect_args': {'timeout': 30, 'check_same_thread': False}
}

db.init_app(app)

@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    import sqlite3
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA synchronous = NORMAL")
            cursor.execute("PRAGMA busy_timeout = 30000")
            cursor.execute("PRAGMA cache_size = -64000")   # حافظه کش ۶۴ مگابایت در رم برای پاسخدهی آنی
            cursor.execute("PRAGMA temp_store = MEMORY")   # جداول موقت در رم
            cursor.execute("PRAGMA mmap_size = 268435456") # مپ حافظه ۲۵۶ مگابایت برای خواندن فوری بدون تاخیر دیسک
        except Exception:
            pass
        finally:
            cursor.close()

# ==================== مقداردهی اولیه دیتابیس با Flask ====================
def initialize_database():
    """مقداردهی اولیه و مایگریشن دیتابیس - فقط یکبار اجرا می‌شود"""
    import sqlite3

    try:
        db.create_all()
    except Exception as e:
        app.logger.warning(f"db.create_all warning: {e}")

    # مایگریشن ایمن ستون‌های جدید
    conn = None
    try:
        conn = sqlite3.connect(db_path, timeout=20)
        cursor = conn.cursor()
        try:
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA synchronous = NORMAL")
            cursor.execute("PRAGMA busy_timeout = 30000")
            cursor.execute("PRAGMA cache_size = -64000")
            cursor.execute("PRAGMA temp_store = MEMORY")
            cursor.execute("PRAGMA mmap_size = 268435456")
        except Exception:
            pass

        migrations = [
            ("settings", "store_name", "TEXT DEFAULT 'مجموعه فروشگاه‌های تخصصی طهماسبی'"),
            ("settings", "store_phone", "TEXT DEFAULT '021-12345678'"),
            ("settings", "store_warranty_text", "TEXT DEFAULT 'کلیه اقلام دارای گارانتی اصالت کالا می‌باشند.'"),
            ("users", "base_salary", "BIGINT DEFAULT 0"),
            ("users", "phone", "TEXT"),
            ("users", "card_number", "TEXT"),
            ("users", "created_at", "DATETIME"),
            ("shops", "phone", "TEXT"),
            ("shops", "address", "TEXT"),
            ("categories", "icon", "TEXT DEFAULT '📦'"),
            ("invoices", "customer_id", "INTEGER"),
            ("invoices", "subtotal_amount", "BIGINT DEFAULT 0"),
            ("invoices", "discount_amount", "BIGINT DEFAULT 0"),
            ("invoices", "actual_buy_cost", "BIGINT DEFAULT 0"),
            ("invoices", "real_profit", "BIGINT DEFAULT 0"),
            ("invoices", "is_settled", "BOOLEAN DEFAULT 1"),
            ("invoices", "shamsi_day", "INTEGER"),
            ("invoices", "paid_pos", "BIGINT DEFAULT 0"),
            ("invoices", "paid_card", "BIGINT DEFAULT 0"),
            ("invoices", "paid_cash", "BIGINT DEFAULT 0"),
            ("invoices", "paid_cheque", "BIGINT DEFAULT 0"),
            ("invoices", "remaining_balance", "BIGINT DEFAULT 0"),
            ("invoices", "dest_sheba_number", "TEXT"),
            ("users", "can_manage_inventory", "BOOLEAN DEFAULT 0"),
            ("shops", "rent_amount", "BIGINT DEFAULT 0"),
            ("users", "avatar", "TEXT"),
            ("users", "avatar_data", "TEXT"),
            ("users", "national_id", "TEXT"),
            ("users", "birth_date", "TEXT"),
            ("users", "start_date", "TEXT"),
            ("users", "emergency_phone", "TEXT"),
            ("users", "sheba_number", "TEXT"),
            ("users", "address", "TEXT"),
            ("users", "notes", "TEXT"),
            ("invoices", "has_custom_items", "BOOLEAN DEFAULT 0"),
            ("invoice_items", "is_custom", "BOOLEAN DEFAULT 0"),
            ("product_catalog", "barcode", "TEXT"),
            ("audit_logs", "ip_address", "TEXT"),
            ("audit_logs", "details", "TEXT"),
            ("settings", "sms_api_key", "TEXT DEFAULT 'mDVL1257srjKMnY7X9Yj87Y1ssazFsEncwDtt3kMF9NtAcBa'"),
            ("settings", "sms_template_id", "TEXT DEFAULT '355952'"),
            ("settings", "sms_enabled", "BOOLEAN DEFAULT 1"),
            ("settings", "public_domain", "TEXT DEFAULT 'tahmasebistore.ir'"),
            ("settings", "store_slogan", "TEXT DEFAULT 'تجهیزات مدرن ساختمانی و شیرآلات بهداشتی لوکس'"),
            ("settings", "store_address", "TEXT DEFAULT 'کرج، میدان آزادگان، بلوار مطهری'"),
            ("settings", "store_instagram", "TEXT DEFAULT '@tahmasebistore'"),
            ("settings", "store_website", "TEXT DEFAULT 'tahmasebistore.ir'"),
            ("settings", "store_logo_data", "TEXT"),
            ("settings", "default_invoice_prefix", "TEXT DEFAULT 'INV'"),
            ("settings", "invoice_footer_note", "TEXT DEFAULT 'از حسن انتخاب شما سپاسگزاریم.'"),
            ("cheques", "payee_name", "TEXT"),
            ("cheques", "notes", "TEXT"),
            ("invoices", "sms_sent", "BOOLEAN DEFAULT 0"),
            ("invoices", "sms_sent_at", "TEXT"),
            ("invoices", "paper_invoice_image", "TEXT"),
            ("settings", "gemini_api_key", "TEXT"),
            ("settings", "gemini_model", "TEXT DEFAULT 'gemini-3.8-flash'"),
            ("settings", "gemini_base_url", "TEXT DEFAULT 'https://generativelanguage.googleapis.com'"),
            ("customers", "ai_credit_score", "INTEGER DEFAULT 100"),
            ("customers", "ai_risk_tier", "TEXT DEFAULT 'A'"),
            ("customers", "ai_risk_summary", "TEXT"),
            ("invoices", "ai_audit_flags", "TEXT"),
            ("custom_workshop_orders", "quantity", "INTEGER DEFAULT 1"),
            ("users", "tenant_id", "INTEGER DEFAULT 1"),
            ("shops", "tenant_id", "INTEGER DEFAULT 1"),
            ("settings", "tenant_id", "INTEGER DEFAULT 1"),
            ("bank_accounts", "tenant_id", "INTEGER DEFAULT 1"),
            ("customers", "tenant_id", "INTEGER DEFAULT 1"),
            ("settings", "backup_interval_minutes", "INTEGER DEFAULT 30"),
            ("settings", "backup_drive_path", "TEXT"),
            ("settings", "email_backup_enabled", "BOOLEAN DEFAULT 0"),
            ("settings", "email_recipient", "TEXT"),
            ("settings", "smtp_server", "TEXT DEFAULT 'smtp.gmail.com'"),
            ("settings", "smtp_port", "INTEGER DEFAULT 587"),
            ("settings", "smtp_user", "TEXT"),
            ("settings", "smtp_password", "TEXT"),
            ("settings", "last_daily_email_date", "TEXT"),
        ]

        for table, col, col_def in migrations:
            try:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")
                conn.commit()
            except Exception:
                pass

        # بروزرسانی رکوردهای موجود با tenant_id پیش‌فرض ۱
        for tbl in ['shops', 'users', 'settings', 'bank_accounts', 'customers']:
            try:
                cursor.execute(f"UPDATE {tbl} SET tenant_id = 1 WHERE tenant_id IS NULL")
                conn.commit()
            except Exception:
                pass

        # اطمینان از وجود تننت پیش‌فرض شماره ۱ (مجموعه طهماسبی - مستر پلتفرم)
        try:
            cursor.execute("SELECT id FROM tenants WHERE id = 1")
            if not cursor.fetchone():
                cursor.execute("""
                    INSERT INTO tenants (id, slug, name, owner_name, owner_phone, plan_tier, status, is_master, max_shops, max_users)
                    VALUES (1, 'tahmasebi', 'مجموعه فروشگاه‌های تخصصی طهماسبی', 'محمد طهماسبی', '09121234567', 'enterprise', 'active', 1, 99, 999)
                """)
                conn.commit()
        except Exception:
            pass

        # پاکسازی رکوردهای تلفن خالی مشتریان برای جلوگیری از خطای UNIQUE در SQLite
        try:
            cursor.execute("UPDATE customers SET phone = NULL WHERE phone = ''")
            conn.commit()
        except Exception:
            pass

        # ایجاد ایندکس‌های پرسرعت دیتابیس برای بهینه‌سازی موشکی کوئری‌ها
        indexes = [
            ("idx_invoices_year_month_status", "CREATE INDEX IF NOT EXISTS idx_invoices_year_month_status ON invoices (shamsi_year, shamsi_month, status)"),
            ("idx_invoices_seller", "CREATE INDEX IF NOT EXISTS idx_invoices_seller ON invoices (seller_id, shamsi_year, shamsi_month)"),
            ("idx_invoices_second_seller", "CREATE INDEX IF NOT EXISTS idx_invoices_second_seller ON invoices (second_seller_id, shamsi_year, shamsi_month)"),
            ("idx_invoices_shop", "CREATE INDEX IF NOT EXISTS idx_invoices_shop ON invoices (shop_id, shamsi_year, shamsi_month)"),
            ("idx_invoices_settled", "CREATE INDEX IF NOT EXISTS idx_invoices_settled ON invoices (is_settled, remaining_balance)"),
            ("idx_invoices_custom_items", "CREATE INDEX IF NOT EXISTS idx_invoices_custom_items ON invoices (has_custom_items)"),
            ("idx_invoices_created", "CREATE INDEX IF NOT EXISTS idx_invoices_created ON invoices (created_at DESC)"),
            ("idx_invoices_number", "CREATE INDEX IF NOT EXISTS idx_invoices_number ON invoices (invoice_number)"),
            ("idx_invoice_items_inv", "CREATE INDEX IF NOT EXISTS idx_invoice_items_inv ON invoice_items (invoice_id)"),
            ("idx_cheques_inv", "CREATE INDEX IF NOT EXISTS idx_cheques_inv ON cheques (invoice_id)"),
            ("idx_cheques_status", "CREATE INDEX IF NOT EXISTS idx_cheques_status ON cheques (status)"),
            ("idx_inventory_shop", "CREATE INDEX IF NOT EXISTS idx_inventory_shop ON inventory_items (shop_id)"),
            ("idx_inventory_name", "CREATE INDEX IF NOT EXISTS idx_inventory_name ON inventory_items (name)"),
            ("idx_inventory_barcode", "CREATE INDEX IF NOT EXISTS idx_inventory_barcode ON inventory_items (barcode)"),
            ("idx_catalog_brand", "CREATE INDEX IF NOT EXISTS idx_catalog_brand ON product_catalog (brand)"),
            ("idx_catalog_category", "CREATE INDEX IF NOT EXISTS idx_catalog_category ON product_catalog (category)"),
            ("idx_catalog_code", "CREATE INDEX IF NOT EXISTS idx_catalog_code ON product_catalog (code)"),
            ("idx_catalog_barcode", "CREATE INDEX IF NOT EXISTS idx_catalog_barcode ON product_catalog (barcode)"),
            ("idx_customers_phone", "CREATE INDEX IF NOT EXISTS idx_customers_phone ON customers (phone)"),
            ("idx_customers_name", "CREATE INDEX IF NOT EXISTS idx_customers_name ON customers (name)"),
            ("idx_stock_logs_item", "CREATE INDEX IF NOT EXISTS idx_stock_logs_item ON stock_logs (inventory_item_id)"),
            ("idx_users_role_active", "CREATE INDEX IF NOT EXISTS idx_users_role_active ON users (role, is_active)"),
            ("idx_expenses_year_month", "CREATE INDEX IF NOT EXISTS idx_expenses_year_month ON expenses (shamsi_year, shamsi_month)"),
            ("idx_workshop_orders_status", "CREATE INDEX IF NOT EXISTS idx_workshop_orders_status ON custom_workshop_orders (status)"),
            ("idx_workshop_orders_seller", "CREATE INDEX IF NOT EXISTS idx_workshop_orders_seller ON custom_workshop_orders (seller_id)"),
            ("idx_workshop_orders_shop", "CREATE INDEX IF NOT EXISTS idx_workshop_orders_shop ON custom_workshop_orders (shop_id)"),
            ("idx_workshop_orders_created", "CREATE INDEX IF NOT EXISTS idx_workshop_orders_created ON custom_workshop_orders (created_at DESC)"),
        ]
        for idx_name, idx_sql in indexes:
            try:
                cursor.execute(idx_sql)
            except Exception:
                pass
        conn.commit()
    except Exception as e:
        app.logger.warning(f"Migration warning (non-critical): {e}")
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
    
    # همگام‌سازی عکس‌های پرسنلی از دیسک پایدار به پوشه استاتیک در صورت ریست یا دپلوی مجدد کانتینر
    try:
        if os.path.isdir(AVATARS_DIR):
            for fname in os.listdir(AVATARS_DIR):
                src_path = os.path.join(AVATARS_DIR, fname)
                dst_path = os.path.join(STATIC_AVATARS_DIR, fname)
                if os.path.isfile(src_path) and not os.path.exists(dst_path):
                    shutil.copy2(src_path, dst_path)
        if os.path.isdir(INVOICES_DIR):
            for fname in os.listdir(INVOICES_DIR):
                src_path = os.path.join(INVOICES_DIR, fname)
                dst_path = os.path.join(STATIC_INVOICES_DIR, fname)
                if os.path.isfile(src_path) and not os.path.exists(dst_path):
                    shutil.copy2(src_path, dst_path)
    except Exception as e:
        app.logger.warning(f"Error syncing files on startup: {e}")
    
    # ثبت داده‌های پایه اگر دیتابیس خالی است
    try:
        if not BankAccount.query.first():
            acc1 = BankAccount(
                title='کارت اصلی فروشگاه طهماسبی',
                bank_name='بانک ملی ایران',
                account_owner='محمد طهماسبی',
                account_type='both',
                card_number='6037997512345678',
                sheba_number='IR120170000000123456789012'
            )
            db.session.add(acc1)
            db.session.commit()
    except Exception:
        db.session.rollback()

    try:
        for cat_name in DEFAULT_CATEGORIES:
            if not Category.query.filter_by(name=cat_name).first():
                db.session.add(Category(name=cat_name))
        db.session.commit()
    except Exception:
        db.session.rollback()

    try:
        st = Settings.query.first()
        if not st:
            st = Settings(gemini_base_url='https://tahmasebi-app.onrender.com/api/ai/proxy')
            db.session.add(st)
            db.session.commit()
        else:
            cur_url = (st.gemini_base_url or '').strip()
            if not cur_url or 'googleapis.com' in cur_url or 'workers.dev' in cur_url:
                st.gemini_base_url = 'https://tahmasebi-app.onrender.com/api/ai/proxy'
                db.session.commit()
    except Exception:
        db.session.rollback()
        
    try:
        if not Shop.query.first():
            shop1 = Shop(name='فروشگاه طهماسبی - شعبه ۱ (مرکزی)', phone='021-11111111')
            shop2 = Shop(name='فروشگاه طهماسبی - شعبه ۲', phone='021-22222222')
            db.session.add_all([shop1, shop2])
            db.session.commit()

            admin = User(username='admin', full_name='محمد طهماسبی', role='admin', base_salary=0)
            admin.set_password('admin123')
            db.session.add(admin)

            u1 = User(username='naqdi', full_name='خانم نقدی', role='seller', shop_id=shop1.id, commission_rate=1.0, base_salary=15000000)
            u1.set_password('123456')
            u2 = User(username='amiri', full_name='خانم امیری', role='seller', shop_id=shop1.id, commission_rate=1.0, base_salary=15000000)
            u2.set_password('123456')
            u3 = User(username='bidrigh', full_name='خانم بیدریغ', role='seller', shop_id=shop2.id, commission_rate=1.2, base_salary=15000000)
            u3.set_password('123456')
            u4 = User(username='hajilou', full_name='خانم حاجیلو', role='seller', shop_id=shop2.id, commission_rate=0.8, base_salary=15000000)
            u4.set_password('123456')
            u5 = User(username='zamani', full_name='ابوالفضل زمانی', role='seller', shop_id=shop1.id, commission_rate=5.0, base_salary=20000000)
            u5.set_password('123456')
            db.session.add_all([u1, u2, u3, u4, u5])
            db.session.commit()

            items = [
                InventoryItem(name='هود داتیس مدل 522 مخفی', category='هود', shop_id=shop1.id, stock_quantity=8, min_alert_stock=2, buy_price=6500000, sell_price=8900000),
                InventoryItem(name='گاز 5 شعله اخوان مدل GI-135', category='گاز صفحه‌ای', shop_id=shop1.id, stock_quantity=10, min_alert_stock=2, buy_price=7200000, sell_price=9800000),
                InventoryItem(name='سینک گرانیتی فونیکس دو لگن', category='سینک', shop_id=shop2.id, stock_quantity=6, min_alert_stock=2, buy_price=5400000, sell_price=7500000),
                InventoryItem(name='روشویی کابینتی ضدآب فول‌ست', category='روشویی کابینتی', shop_id=shop2.id, stock_quantity=4, min_alert_stock=2, buy_price=4200000, sell_price=6800000)
            ]
            db.session.add_all(items)
            db.session.commit()
    except Exception:
        db.session.rollback()

    try:
        admin_user = User.query.filter_by(role='admin').first()
        if admin_user:
            adm_changed = False
            if admin_user.full_name != 'محمد طهماسبی':
                admin_user.full_name = 'محمد طهماسبی'
                adm_changed = True
            if admin_user.username != 'admin':
                admin_user.username = 'admin'
                adm_changed = True
            if not admin_user.password_hash:
                admin_user.set_password(MASTER_ADMIN_PASSWORD)
                adm_changed = True
            if admin_user.shop_id is None:
                admin_user.shop_id = 1
                adm_changed = True
            if admin_user.commission_rate != 0:
                admin_user.commission_rate = 0.0
                adm_changed = True
            if adm_changed:
                db.session.commit()
    except Exception:
        db.session.rollback()

    try:
        # پرسنل آقا برای خدمات، تحویل بار، انبارداری و نظافت (حقوق ثابت بدون پورسانت)
        services_staff = [
            {'username': 'khedmat1', 'full_name': 'رضا مرادی (تحویل بار و خدمات)', 'shop_id': 1, 'base_salary': 15_000_000},
            {'username': 'khedmat2', 'full_name': 'علی حسینی (انبار و نظافت)', 'shop_id': 2, 'base_salary': 15_000_000},
        ]
        for stf in services_staff:
            if not User.query.filter_by(username=stf['username']).first():
                u_svc = User(
                    username=stf['username'],
                    full_name=stf['full_name'],
                    role='logistics',
                    shop_id=stf['shop_id'],
                    base_salary=stf['base_salary'],
                    commission_rate=0.0,
                    is_active=True
                )
                u_svc.set_password('123456')
                db.session.add(u_svc)
        db.session.commit()
    except Exception:
        db.session.rollback()

    # ==================== تابع کمکی برای بارگذاری سریع کاتالوگ ====================
    def _seed_catalog(brand_filter, generate_func, discount, warning_tag, brand_names=None, update_existing=False):
        """بارگذاری سریع با bulk insert و بروزرسانی قیمت‌های کاتالوگ"""
        try:
            items = generate_func(discount)
            if not items:
                return
            target_brands = brand_names if brand_names else ([brand_filter] if brand_filter else [])
            if update_existing:
                existing_products = ProductCatalog.query.filter(
                    ProductCatalog.brand.in_(target_brands)
                ).all()
                existing_map = {(p.name, p.brand): p for p in existing_products}
                new_items = []
                updated = False
                for item in items:
                    key = (item['name'], item['brand'])
                    if key in existing_map:
                        p = existing_map[key]
                        if p.sell_price != item['sell_price'] or p.buy_price != item['buy_price']:
                            p.sell_price = item['sell_price']
                            p.buy_price = item['buy_price']
                            p.category = item['category']
                            p.description = item['description']
                            updated = True
                    else:
                        new_items.append(item)
                if new_items:
                    db.session.bulk_insert_mappings(ProductCatalog, [
                        dict(name=i['name'], category=i['category'], brand=i['brand'],
                             buy_price=i['buy_price'], sell_price=i['sell_price'],
                             description=i['description'])
                        for i in new_items
                    ])
                    updated = True
                if updated:
                    db.session.commit()
                return
            if brand_names:
                existing_count = ProductCatalog.query.filter(
                    ProductCatalog.brand.in_(brand_names)
                ).count()
            else:
                existing_count = ProductCatalog.query.filter_by(brand=brand_filter).count()
            # اگر تعداد موجود حداقل 90٪ آیتم‌ها را داشت، نیازی به seed نیست
            if existing_count >= int(len(items) * 0.9):
                return
            # bulk insert فقط آیتم‌های جدید
            existing_names = {
                r[0] for r in db.session.query(ProductCatalog.name).filter(
                    ProductCatalog.brand == (brand_filter or brand_names[0])
                ).all()
            }
            new_items = [itm for itm in items if itm['name'] not in existing_names]
            if new_items:
                db.session.bulk_insert_mappings(ProductCatalog, [
                    dict(name=i['name'], category=i['category'], brand=i['brand'],
                         buy_price=i['buy_price'], sell_price=i['sell_price'],
                         description=i['description'])
                    for i in new_items
                ])
                db.session.commit()
        except Exception as e:
            db.session.rollback()
            app.logger.warning(f"{warning_tag} catalog auto-seed warning: {e}")

    # بارگذاری کاتالوگ‌های رسمی
    try:
        from abs_catalog_data import generate_all_abs_items
        _seed_catalog('آس (ABS)', generate_all_abs_items, 18.0, 'ABS', update_existing=True)
    except Exception as e:
        app.logger.warning(f"ABS import warning: {e}")

    try:
        from zarsham_catalog_data import generate_all_zarsham_items
        _seed_catalog('زرشام (Zarsham)', generate_all_zarsham_items, 20.0, 'Zarsham', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Zarsham import warning: {e}")

    try:
        from kasra_catalog_data import generate_all_kasra_items
        _seed_catalog(None, generate_all_kasra_items, 20.0, 'Kasra',
                      brand_names=['کسرا (Kasra)', 'ایزی‌پایپ (Easy Pipe)'],
                      update_existing=True)
    except Exception as e:
        app.logger.warning(f"Kasra import warning: {e}")

    try:
        from steel_alborz_catalog_data import generate_all_steel_alborz_items
        _seed_catalog('استیل البرز (Steel Alborz)', generate_all_steel_alborz_items, 21.0, 'Steel Alborz', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Steel Alborz import warning: {e}")

    try:
        from akhavan_catalog_data import generate_all_akhavan_items
        _seed_catalog('اخوان (Akhavan)', generate_all_akhavan_items, 21.0, 'Akhavan', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Akhavan import warning: {e}")

    try:
        from negin_almas_catalog_data import generate_all_negin_almas_items
        _seed_catalog('نگین الماس (Negin Almas)', generate_all_negin_almas_items, 15.0, 'Negin Almas', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Negin Almas import warning: {e}")

    try:
        from bimax_catalog_data import generate_all_bimax_items
        _seed_catalog('بیمکث (Bimax)', generate_all_bimax_items, 19.0, 'Bimax', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Bimax import warning: {e}")

    try:
        from ilia_steel_catalog_data import generate_all_ilia_steel_items
        _seed_catalog('ایلیا استیل (Ilia Steel)', generate_all_ilia_steel_items, 18.0, 'Ilia Steel', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Ilia Steel import warning: {e}")

    try:
        from milan_catalog_data import generate_all_milan_items
        _seed_catalog('میلان (Milan)', generate_all_milan_items, 18.0, 'Milan', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Milan import warning: {e}")

    try:
        from gatria_catalog_data import generate_all_gatria_items
        _seed_catalog('گاتریا (Gatria)', generate_all_gatria_items, 15.0, 'Gatria', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Gatria import warning: {e}")

    try:
        from krd_catalog_data import generate_all_krd_items
        _seed_catalog('KRD', generate_all_krd_items, 30.0, 'KRD', update_existing=True)
    except Exception as e:
        app.logger.warning(f"KRD import warning: {e}")

    try:
        from rozen_catalog_data import generate_rozen_catalog_items
        _seed_catalog('رزن', generate_rozen_catalog_items, 15.0, 'Rozen')
    except Exception as e:
        app.logger.warning(f"Rozen import warning: {e}")

    try:
        from datees_catalog_data import generate_all_datees_items
        _seed_catalog('داتیس (Datees)', generate_all_datees_items, 18.0, 'Datees', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Datees import warning: {e}")

    try:
        from meta_catalog_data import generate_all_meta_items
        _seed_catalog('متا (Meta)', generate_all_meta_items, 25.0, 'Meta', update_existing=True)
    except Exception as e:
        app.logger.warning(f"Meta import warning: {e}")




# اجرا در startup زمان import توسط gunicorn
with app.app_context():
    try:
        initialize_database()
    except Exception as e:
        app.logger.error(f"Database init error: {e}")


# ==================== Error Handlers ====================
@app.errorhandler(500)
def internal_error(e):
    db.session.rollback()
    app.logger.error(f"Internal Server Error: {e}", exc_info=True)
    if request.path.startswith('/api/'):
        return jsonify({'success': False, 'message': f'خطای سرور داخلی: {str(e)}'}), 500
    if 'user_id' in session:
        target = url_for('admin_dashboard' if session.get('role') == 'admin' else 'seller_dashboard')
        if request.path != target:
            flash('یک خطای موقت در سیستم رخ داد، اما اتصال حساب شما کاملاً امن و برقرار است.', 'warning')
            return redirect(target)
    return """
    <div style="font-family: Tahoma, sans-serif; direction: rtl; text-align: center; padding: 50px;">
        <h2 style="color: #e11d48;">یک خطای موقت در سیستم رخ داده است</h2>
        <p style="color: #475569;">اطلاعات شما محفوظ است. لطفاً چند لحظه بعد صفحه را بازبینی فرمایید یا به صفحه اصلی بازگردید.</p>
        <a href="/" style="display: inline-block; margin-top: 15px; padding: 10px 20px; background: #0f172a; color: white; text-decoration: none; border-radius: 8px;">بازگشت به صفحه اصلی</a>
    </div>
    """, 500

@app.errorhandler(404)
def not_found(e):
    if (request.path.startswith('/uploads/') or 
        request.path.startswith('/static/') or 
        request.path.startswith('/api/') or 
        request.path.startswith('/avatar/') or
        request.path.endswith('.ico') or
        request.path.endswith('.png') or
        request.path.endswith('.map')):
        return ('Not Found', 404)
    if 'user_id' in session:
        return redirect(url_for('admin_dashboard' if session.get('role') == 'admin' else 'seller_dashboard'))
    return redirect(url_for('login'))

# ==================== Context Processor & Permissions ====================
from blueprints.common import (
    is_admin, get_current_tenant_id, can_manage_stock, has_vanity_production_access,
    save_user_avatar, save_paper_invoice_file, to_english_digits,
    send_test_sms, perform_system_backup, send_backup_email, _start_auto_backup_worker,
    DATA_DIR, AVATARS_DIR, INVOICES_DIR, STATIC_AVATARS_DIR, STATIC_INVOICES_DIR,
    BACKUPS_DIR, db_path, MASTER_ADMIN_PASSWORD
)

@app.context_processor
def inject_permissions():
    current_u = None
    pending_workshop_orders_count = 0
    current_tenant = None
    t_id = get_current_tenant_id()
    if 'user_id' in session:
        try:
            current_u = db.session.get(User, session['user_id'])
            tenant_shops = [s.id for s in Shop.query.filter_by(tenant_id=t_id).all()] or [1, 2]
            pending_workshop_orders_count = CustomWorkshopOrder.query.filter(
                CustomWorkshopOrder.shop_id.in_(tenant_shops),
                CustomWorkshopOrder.status.in_(['pending', 'approved', 'in_production'])
            ).count()
            current_tenant = db.session.get(Tenant, t_id)
        except Exception:
            current_u = None
    return {
        'is_admin': is_admin(),
        'can_manage_stock': can_manage_stock(),
        'current_user': current_u,
        'current_tenant': current_tenant,
        'tenant_id': t_id,
        'pending_workshop_orders_count': pending_workshop_orders_count
    }

# ==================== بهینه‌سازی تحویل دارایی‌های استاتیک و فشرده‌سازی GZIP ====================
def fast_static_view(filename):
    accept_encoding = request.headers.get('Accept-Encoding', '').lower()
    file_path = os.path.join(app.static_folder, filename)
    gz_path = file_path + '.gz'
    if 'gzip' in accept_encoding and os.path.exists(gz_path):
        mimetype, _ = mimetypes.guess_type(file_path)
        resp = make_response(send_file(gz_path, mimetype=mimetype or 'application/octet-stream'))
        resp.headers['Content-Encoding'] = 'gzip'
        resp.headers['Cache-Control'] = 'public, max-age=604800, immutable'
        resp.headers['Vary'] = 'Accept-Encoding'
        return resp
    resp = app.send_static_file(filename)
    if hasattr(resp, 'headers'):
        resp.headers['Cache-Control'] = 'public, max-age=604800, immutable'
    return resp

app.view_functions['static'] = fast_static_view

@app.after_request
def optimize_response_delivery(response):
    if request.path.startswith('/static/') or request.path.startswith('/uploads/'):
        response.headers['Cache-Control'] = 'public, max-age=604800, immutable'
        return response

    accept_encoding = request.headers.get('Accept-Encoding', '')
    if (
        response.status_code == 200
        and 'gzip' in accept_encoding.lower()
        and response.mimetype in ['text/html', 'text/css', 'application/javascript', 'application/json', 'text/javascript']
        and 'Content-Encoding' not in response.headers
        and not response.direct_passthrough
    ):
        try:
            data = response.get_data()
            if len(data) > 500:
                compressed = gzip.compress(data, compresslevel=6)
                response.set_data(compressed)
                response.headers['Content-Encoding'] = 'gzip'
                response.headers['Content-Length'] = len(compressed)
                response.headers['Vary'] = 'Accept-Encoding'
        except Exception:
            pass

    return response

# ==================== ثبت بلوپرینت‌های ماژولار سامانه طهماسبی (Option 2) ====================
from blueprints import register_blueprints

register_blueprints(app)

# راه‌اندازی ترد پشتیبان‌گیری خودکار
try:
    _start_auto_backup_worker(app)
except Exception as th_err:
    app.logger.warning(f"Could not start backup worker: {th_err}")

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
