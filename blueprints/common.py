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
import requests
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill
import logging

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash,
    session, send_file, send_from_directory, jsonify, Response,
    make_response, current_app
)
from sqlalchemy import func, event, and_, or_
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

logger = logging.getLogger('tahmasebi')
app = current_app

# Paths & Directories
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
templates_dir = os.path.join(BASE_DIR, 'templates')
if not os.path.exists(templates_dir) or not os.path.exists(os.path.join(templates_dir, 'login.html')):
    templates_dir = BASE_DIR

MASTER_ADMIN_PASSWORD = os.environ.get('MASTER_ADMIN_PASSWORD', 'king68abolfazl@68')

LIARA_VOLUME = os.environ.get('LIARA_VOLUME_PATH', '')
RAILWAY_VOLUME = os.environ.get('RAILWAY_VOLUME_MOUNT_PATH', '')
CUSTOM_DATA_DIR = os.environ.get('DATA_DIR', '')

DATA_DIR = os.path.join(BASE_DIR, 'instance')
target_volume = LIARA_VOLUME or RAILWAY_VOLUME or CUSTOM_DATA_DIR
if not target_volume and os.path.isdir('/data'):
    target_volume = '/data'

if target_volume:
    try:
        os.makedirs(target_volume, exist_ok=True)
        test_file = os.path.join(target_volume, '.sqlite_write_test')
        with open(test_file, 'w') as f:
            f.write('ok')
        if os.path.exists(test_file):
            os.remove(test_file)
            DATA_DIR = target_volume
    except Exception as e:
        logger.warning(f"Could not write to volume ({target_volume}): {e}. Using fallback instance directory.")

os.makedirs(DATA_DIR, exist_ok=True)
AVATARS_DIR = os.path.join(DATA_DIR, 'uploads', 'avatars')
os.makedirs(AVATARS_DIR, exist_ok=True)
STATIC_AVATARS_DIR = os.path.join(BASE_DIR, 'static', 'uploads', 'avatars')
os.makedirs(STATIC_AVATARS_DIR, exist_ok=True)
INVOICES_DIR = os.path.join(DATA_DIR, 'uploads', 'invoices')
os.makedirs(INVOICES_DIR, exist_ok=True)
STATIC_INVOICES_DIR = os.path.join(BASE_DIR, 'static', 'uploads', 'invoices')
os.makedirs(STATIC_INVOICES_DIR, exist_ok=True)
BACKUPS_DIR = os.path.join(DATA_DIR, 'backups')
os.makedirs(BACKUPS_DIR, exist_ok=True)

db_file_abs = os.path.abspath(os.path.join(DATA_DIR, 'tahmasebi_store_persistent.db'))
db_path = db_file_abs


# Helper Functions
def to_english_digits(text):
    """تبدیل خودکار ارقام فارسی و عربی به ارقام استاندارد انگلیسی و حذف فاصله‌های اضافی"""
    if not text:
        return ''
    text = str(text).strip()
    persian_digits = '۰۱۲۳۴۵۶۷۸۹'
    arabic_digits = '٠١٢٣٤٥٦٧٨٩'
    for i in range(10):
        text = text.replace(persian_digits[i], str(i)).replace(arabic_digits[i], str(i))
    return text.strip()


def save_user_avatar(user, base64_data=None, file_obj=None):
    """ذخیره پایدار و قطعی عکس پرسنلی (بیس۶۴ کراپ‌شده یا فایل آپلودی)"""
    try:
        filename = None
        b64_str = None
        
        # ۱. در صورتی که فایل خام ارسال شده باشد
        if file_obj and hasattr(file_obj, 'filename') and file_obj.filename:
            ext = file_obj.filename.rsplit('.', 1)[-1].lower() if '.' in file_obj.filename else 'jpg'
            if ext not in ['jpg', 'jpeg', 'png', 'webp']:
                ext = 'jpg'
            filename = f"avatar_{user.id}_{int(time.time())}.{ext}"
            file_bytes = file_obj.read()
            if not file_bytes:
                return False, None, None, "فایل ارسالی خالی است"
            b64_str = f"data:image/{ext};base64," + base64.b64encode(file_bytes).decode('utf-8')

            file_path = os.path.join(AVATARS_DIR, filename)
            try:
                with open(file_path, 'wb') as out_f:
                    out_f.write(file_bytes)
            except Exception as disk_err:
                logger.warning(f"Failed to save avatar to disk: {disk_err}")

            try:
                stat_path = os.path.join(STATIC_AVATARS_DIR, filename)
                if os.path.abspath(file_path) != os.path.abspath(stat_path):
                    with open(stat_path, 'wb') as out_f:
                        out_f.write(file_bytes)
            except Exception as stat_err:
                logger.warning(f"Failed to copy avatar to static: {stat_err}")

        # ۲. در صورتی که رشته Base64 ارسال شده باشد (کراپ Canvas)
        elif base64_data:
            if ',' in base64_data:
                header, encoded = base64_data.split(',', 1)
                mime_type = header.split(':')[1].split(';')[0] if ':' in header else 'image/jpeg'
            else:
                encoded = base64_data
                mime_type = 'image/jpeg'
                base64_data = 'data:image/jpeg;base64,' + encoded
            
            img_bytes = base64.b64decode(encoded)
            ext = mime_type.split('/')[-1].replace('jpeg', 'jpg')
            if ext not in ['jpg', 'png', 'webp']:
                ext = 'jpg'
            filename = f"avatar_{user.id}_{int(time.time())}.{ext}"
            b64_str = base64_data

            file_path = os.path.join(AVATARS_DIR, filename)
            try:
                with open(file_path, 'wb') as out_f:
                    out_f.write(img_bytes)
            except Exception as disk_err:
                logger.warning(f"Failed to write avatar to AVATARS_DIR: {disk_err}")
                
            try:
                stat_path = os.path.join(STATIC_AVATARS_DIR, filename)
                if os.path.abspath(file_path) != os.path.abspath(stat_path):
                    with open(stat_path, 'wb') as out_f:
                        out_f.write(img_bytes)
            except Exception as stat_err:
                logger.warning(f"Failed to copy base64 avatar to static: {stat_err}")

        if filename:
            if user.avatar and user.avatar != filename:
                old_name = os.path.basename(user.avatar)
                for folder in [AVATARS_DIR, STATIC_AVATARS_DIR]:
                    old_path = os.path.join(folder, old_name)
                    if os.path.exists(old_path):
                        try:
                            os.remove(old_path)
                        except Exception:
                            pass

            user.avatar = filename
            user.avatar_data = b64_str
            session['avatar'] = filename
            return True, filename, b64_str, "تصویر با موفقیت ذخیره شد."
        return False, None, None, "داده تصویری نامعتبر است"
    except Exception as e:
        logger.error(f"Error in save_user_avatar: {e}", exc_info=True)
        return False, None, None, str(e)


def save_paper_invoice_file(file_obj):
    """ذخیره امن و یکتای تصویر فاکتور دفتری/دست‌نویس بر روی دیسک با پشتیبانی از کلاود"""
    if not file_obj or not getattr(file_obj, 'filename', None):
        return None
    from werkzeug.utils import secure_filename
    filename = secure_filename(file_obj.filename)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ['.jpg', '.jpeg', '.png', '.webp', '.pdf']:
        ext = '.jpg'
    now_str = jdatetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    unique_name = f"paper_inv_{now_str}_{random.randint(1000, 9999)}{ext}"
    
    for d in [STATIC_INVOICES_DIR, INVOICES_DIR]:
        try:
            os.makedirs(d, exist_ok=True)
            target_p = os.path.join(d, unique_name)
            file_obj.seek(0)
            file_obj.save(target_p)
        except Exception as ex:
            logger.warning(f"Failed to save paper invoice image to {d}: {ex}")
    return unique_name


def ensure_workshop_shop():
    """تضمین وجود کارگاه ساخت و خدمات طهماسبی در دیتابیس به عنوان شعبه/انبار ۳"""
    try:
        workshop = Shop.query.filter((Shop.id == 3) | (Shop.name.contains('کارگاه'))).first()
        if not workshop:
            tenant = Tenant.query.first()
            if tenant and (tenant.max_shops or 0) < 5:
                tenant.max_shops = 5
            workshop = Shop(
                id=3,
                tenant_id=tenant.id if tenant else 1,
                name='کارگاه ساخت و خدمات طهماسبی',
                phone='021-33333333',
                address='کارگاه مرکزی ساخت کابینت روشویی و مصنوعات فلزی'
            )
            db.session.add(workshop)
            db.session.commit()
        return workshop
    except Exception:
        db.session.rollback()
        return None


# Authentication & Permissions
def is_admin():
    return session.get('role') == 'admin'

def get_current_tenant_id():
    """شناسه تننت کاربر فعلی با fallback مطمئن به تننت پیش‌فرض طهماسبی (۱)"""
    return session.get('tenant_id') or 1

def can_manage_stock():
    if 'user_id' not in session:
        return False
    if session.get('role') == 'admin':
        return True
    if 'can_manage_inventory' in session:
        return bool(session.get('can_manage_inventory'))
    user = db.session.get(User, session['user_id'])
    return bool(user and getattr(user, 'can_manage_inventory', False))

def has_vanity_production_access():
    """بررسی دسترسی به خط تولید کارگاه برای مدیریت کل، ابوالفضل زمانی و مسئولان مجاز"""
    if 'user_id' not in session:
        return False
    user_role = session.get('role', '')
    user_name = session.get('username', '')
    if user_role in ['admin', 'manager'] or is_admin() or session.get('can_manage_inventory', False):
        return True
    if user_name in ['admin', 'zamani', 'abolfazl']:
        return True
    return False


# SMS & Backups
def send_test_sms(phone, template_id=None):
    """ارسال پیامک آزمایشی به شماره مشخص"""
    settings = Settings.query.first()
    if not settings or not settings.sms_api_key:
        return False, "کلید API سامانه پیامکی در تنظیمات ثبت نشده است."
    api_key = settings.sms_api_key.strip()
    template_id = template_id or getattr(settings, 'sms_template_id', None) or '100000'
    domain = (settings.public_domain if settings and settings.public_domain else 'tahmasebistore.ir').strip()
    if not domain.startswith('http://') and not domain.startswith('https://'):
        domain = f"https://{domain}"
        
    payload = {
        "mobile": phone,
        "templateId": template_id,
        "parameters": [
            {"name": "NAME", "value": "مدیریت محترم"},
            {"name": "INVOICE", "value": "TEST-101"},
            {"name": "CODE", "value": "101"},
            {"name": "LINK", "value": domain}
        ]
    }
    headers = {
        "X-API-KEY": api_key,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    try:
        resp = requests.post("https://api.sms.ir/v1/send/verify", json=payload, headers=headers, timeout=12)
        resp_json = {}
        try:
            resp_json = resp.json()
        except Exception:
            pass
        is_success = resp.status_code in [200, 201] and (
            resp_json.get('status') == 1 or 
            resp_json.get('isSuccessful') is True or 
            'data' in resp_json
        )
        if is_success:
            return True, f"پیامک آزمایشی با موفقیت به شماره {phone} ارسال گردید."
        else:
            err = resp_json.get('message') or resp.text or f"کد وضعیت {resp.status_code}"
            return False, f"خطای درگاه پیامک: {err}"
    except Exception as ex:
        return False, f"خطای ارتباط با سامانه پیامکی: {str(ex)}"


def perform_system_backup(label="auto"):
    """تهیه نسخه پشتیبان آنلاین با کپی Hot SQLite Backup"""
    try:
        now_j = jdatetime.datetime.now()
        date_str = now_j.strftime("%Y%m%d_%H%M%S")
        shamsi_label = now_j.strftime("%Y/%m/%d %H:%M")
        filename = f"Backup_Tahmasebi_{label}_{date_str}.db"
        dest_file = os.path.join(BACKUPS_DIR, filename)

        source_conn = sqlite3.connect(db_path, timeout=30)
        dest_conn = sqlite3.connect(dest_file)
        with dest_conn:
            source_conn.backup(dest_conn)
        dest_conn.close()
        source_conn.close()

        file_size = os.path.getsize(dest_file)
        logger.info(f"System backup created: {filename} ({file_size} bytes)")

        drive_copied = False
        drive_dest_path = None
        try:
            settings = Settings.query.first()
            if settings and settings.backup_drive_path:
                target_drive = settings.backup_drive_path.strip()
                if os.path.isdir(target_drive) or (len(target_drive) == 2 and target_drive[1] == ':'):
                    os.makedirs(target_drive, exist_ok=True)
                    drive_dest_path = os.path.join(target_drive, filename)
                    shutil.copy2(dest_file, drive_dest_path)
                    drive_copied = True
        except Exception as drv_err:
            logger.warning(f"Drive copy warning: {drv_err}")

        try:
            all_backups = sorted(
                [os.path.join(BACKUPS_DIR, f) for f in os.listdir(BACKUPS_DIR) if f.endswith('.db')],
                key=os.path.getmtime
            )
            while len(all_backups) > 20:
                old_file = all_backups.pop(0)
                try:
                    os.remove(old_file)
                except OSError:
                    pass
        except Exception as rot_err:
            logger.warning(f"Backup rotation warning: {rot_err}")

        return {
            'success': True,
            'filename': filename,
            'size': file_size,
            'shamsi_time': shamsi_label,
            'path': dest_file,
            'drive_copied': drive_copied,
            'drive_dest': drive_dest_path
        }
    except Exception as e:
        logger.error(f"Backup creation error: {e}", exc_info=True)
        return {'success': False, 'error': str(e)}


def send_backup_email(file_path=None, recipient=None, custom_subject=None):
    """ارسال ایمیل حاوی فایل بکاپ دیتابیس به جیمیل مدیریت"""
    try:
        settings = Settings.query.first()
        if not settings or not settings.email_backup_enabled:
            return {'success': False, 'message': 'ارسال ایمیل بکاپ غیرفعال است.'}

        to_email = recipient or settings.email_recipient
        if not to_email:
            return {'success': False, 'message': 'آدرس ایمیل گیرنده تعیین نشده است.'}

        smtp_user = settings.smtp_user or to_email
        smtp_pass = settings.smtp_password
        if not smtp_pass:
            return {'success': False, 'message': 'رمز عبور اختصاصی (App Password) جیمیل وارد نشده است.'}

        smtp_srv = settings.smtp_server or 'smtp.gmail.com'
        smtp_p = safe_int(settings.smtp_port, 587)

        if not file_path or not os.path.exists(file_path):
            all_backups = sorted(
                [os.path.join(BACKUPS_DIR, f) for f in os.listdir(BACKUPS_DIR) if f.endswith('.db')],
                key=os.path.getmtime
            )
            if not all_backups:
                b_res = perform_system_backup(label="email_auto")
                file_path = b_res.get('path')
            else:
                file_path = all_backups[-1]

        if not file_path or not os.path.exists(file_path):
            return {'success': False, 'message': 'فایل نسخه پشتیبان یافت نشد.'}

        import smtplib
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText
        from email.mime.base import MIMEBase
        from email import encoders

        now_j = jdatetime.datetime.now()
        date_str = now_j.strftime("%Y/%m/%d - %H:%M")
        fname = os.path.basename(file_path)
        fsize_mb = round(os.path.getsize(file_path) / (1024 * 1024), 2)
        subject = custom_subject or f"🛡️ نسخه پشتیبان دیتابیس فروشگاه طهماسبی - {now_j.strftime('%Y/%m/%d')}"

        msg = MIMEMultipart()
        msg['From'] = smtp_user
        msg['To'] = to_email
        msg['Subject'] = subject

        body = f"""سلام و احترام،
نسخه پشتیبان روزانه دیتابیس سامانه مدیریت فروشگاه‌های طهماسبی با موفقیت تهیه و ضمیمه این ایمیل گردید.

مشخصات فایل پشتیبان:
- تاریخ و ساعت شمسی: {date_str}
- نام فایل: {fname}
- حجم دیتابیس: {fsize_mb} مگابایت
- مکان استقرار: سرور ابری لیارا (دیسک پایدار /data)

با احترام،
سیستم خودکار پشتیبان‌گیری هوشمند طهماسبی"""
        msg.attach(MIMEText(body, 'plain', 'utf-8'))

        with open(file_path, "rb") as attachment:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(attachment.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f"attachment; filename= {fname}")
        msg.attach(part)

        server = smtplib.SMTP(smtp_srv, smtp_p, timeout=25)
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, [to_email], msg.as_string())
        server.quit()

        return {'success': True, 'message': f'ایمیل پشتیبان با موفقیت به {to_email} ارسال شد.'}
    except Exception as e:
        logger.error(f"Email backup error: {e}", exc_info=True)
        return {'success': False, 'error': str(e)}


_backup_thread_started = False
def _start_auto_backup_worker(flask_app=None):
    global _backup_thread_started
    if _backup_thread_started:
        return
    _backup_thread_started = True

    def _worker():
        import threading
        time.sleep(120)
        while True:
            try:
                app_target = flask_app or current_app
                with app_target.app_context():
                    settings = Settings.query.first()
                    interval_mins = getattr(settings, 'backup_interval_minutes', 30) or 30
                    perform_system_backup(label="auto_30min")

                    now_dt = datetime.now()
                    now_j = jdatetime.datetime.now()
                    today_str = now_j.strftime("%Y/%m/%d")

                    if getattr(settings, 'email_backup_enabled', False) and (now_dt.hour >= 23 or (now_dt.hour == 22 and now_dt.minute >= 45)):
                        if getattr(settings, 'last_daily_email_date', '') != today_str:
                            email_res = send_backup_email(custom_subject=f"🛡️ نسخه پشتیبان روزانه فروشگاه طهماسبی - {today_str}")
                            if email_res.get('success'):
                                settings.last_daily_email_date = today_str
                                db.session.commit()
            except Exception as worker_err:
                logger.error(f"Auto backup worker error: {worker_err}")
            time.sleep(1800)

    import threading
    t = threading.Thread(target=_worker, daemon=True, name="TahmasebiAutoBackupThread")
    t.start()
