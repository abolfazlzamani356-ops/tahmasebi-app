# -*- coding: utf-8 -*-
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response
from blueprints.common import *

core_bp = Blueprint('core', __name__)

@core_bp.route('/favicon.ico')
def favicon():
    return ('', 204)


@core_bp.route('/uploads/avatars/<path:filename>')
def serve_avatar(filename):
    safe_name = os.path.basename(filename)
    ext = safe_name.rsplit('.', 1)[-1].lower() if '.' in safe_name else 'jpg'
    avatar_mimetypes = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}
    mimetype = avatar_mimetypes.get(ext, 'image/jpeg')

    # ۱. جستجو و استخراج مستقیم از دیتابیس (سریع‌ترین و مطمئن‌ترین حالت در کلاود بدون نیاز به دیسک)
    try:
        user = User.query.filter((User.avatar == safe_name) | (User.avatar == filename)).first()
        if not user and safe_name.startswith('avatar_'):
            parts = safe_name.split('_')
            if len(parts) >= 2 and parts[1].isdigit():
                user = db.session.get(User, int(parts[1]))
        if user and getattr(user, 'avatar_data', None) and user.avatar_data.startswith('data:image'):
            _, encoded = user.avatar_data.split(',', 1)
            img_bytes = base64.b64decode(encoded)
            resp = Response(img_bytes, mimetype=mimetype)
            resp.headers['Cache-Control'] = 'public, max-age=86400'
            return resp
    except Exception as e:
        app.logger.warning(f"Error serving avatar from database: {e}")

    # ۲. خواندن مستقیم بایت‌های تصویر از دیسک
    candidates = [
        os.path.join(STATIC_AVATARS_DIR, safe_name),
        os.path.join(AVATARS_DIR, safe_name),
        os.path.join('/data/uploads/avatars', safe_name),
        os.path.join(app.root_path, 'instance', 'uploads', 'avatars', safe_name),
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                with open(path, 'rb') as f:
                    file_bytes = f.read()
                resp = Response(file_bytes, mimetype=mimetype)
                resp.headers['Cache-Control'] = 'public, max-age=86400'
                return resp
            except Exception:
                pass

    return ('تصویر پرسنلی یافت نشد', 404)


@core_bp.route('/uploads/invoices/<path:filename>')
def serve_invoice_image(filename):
    """سرو مستقیم تصویر فاکتور دفتری با کش مرورگر"""
    safe_name = os.path.basename(filename)
    ext = safe_name.rsplit('.', 1)[-1].lower() if '.' in safe_name else 'jpg'
    img_mimetypes = {
        'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
        'png': 'image/png', 'webp': 'image/webp', 'pdf': 'application/pdf'
    }
    mimetype = img_mimetypes.get(ext, 'image/jpeg')

    candidates = [
        os.path.join(STATIC_INVOICES_DIR, safe_name),
        os.path.join(INVOICES_DIR, safe_name),
        os.path.join(app.root_path, 'static', 'uploads', 'invoices', safe_name),
        os.path.join(DATA_DIR, 'uploads', 'invoices', safe_name),
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                with open(path, 'rb') as f:
                    file_bytes = f.read()
                resp = Response(file_bytes, mimetype=mimetype)
                resp.headers['Cache-Control'] = 'public, max-age=86400'
                return resp
            except Exception:
                pass
    return ('تصویر فاکتور دفتری یافت نشد', 404)


@core_bp.route('/ping')
@core_bp.route('/health')
def health_ping():
    """بررسی وضعیت سلامت، پلتفرم اجرایی و نسخه سرور بدون نیاز به لاگین"""
    is_foreign = bool(os.environ.get('RENDER') or os.environ.get('RENDER_INSTANCE_ID'))
    return jsonify({
        'status': 'ok',
        'server': 'Render (خارج از کشور)' if is_foreign else 'Liara (سرور ایران)',
        'proxy_available': True,
        'version': 'v15-proxy-ready',
        'timestamp': time.time()
    }), 200


@core_bp.route('/sw.js')
def serve_sw():
    response = make_response(send_from_directory('static', 'sw.js'))
    response.headers['Content-Type'] = 'application/javascript'
    response.headers['Service-Worker-Allowed'] = '/'
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return response


@core_bp.route('/manifest.json')
def serve_manifest():
    response = make_response(send_from_directory('static', 'manifest.json'))
    response.headers['Content-Type'] = 'application/manifest+json'
    return response


@core_bp.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if session.get('role') == 'admin':
        return redirect(url_for('admin_dashboard'))
    return redirect(url_for('seller_dashboard'))


@core_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        
        # بررسی تطابق با رمزهای مدیریت (رمز عادی یا نجات)
        is_direct_admin = (username.lower() == 'admin' and (password in ['admin123', MASTER_ADMIN_PASSWORD]))
        
        user = User.query.filter(func.lower(User.username) == username.lower()).first()
        
        # اگر کاربر admin است ولی غیرفعال شده یا هنوز ساخته نشده بود، آن را بازیابی/فعال کنیم
        if is_direct_admin:
            if not user:
                user = User.query.filter_by(role='admin').first()
            if not user:
                user = User(username='admin', full_name='محمد طهماسبی', role='admin', base_salary=0, shop_id=1, is_active=True)
                user.set_password(MASTER_ADMIN_PASSWORD)
                db.session.add(user)
                db.session.commit()
            else:
                user.is_active = True
                user.role = 'admin'
                user.username = 'admin'
                if not user.full_name:
                    user.full_name = 'محمد طهماسبی'
                if not user.password_hash:
                    user.set_password(MASTER_ADMIN_PASSWORD)
                db.session.commit()

        is_admin_master = (user and user.role == 'admin' and (password == MASTER_ADMIN_PASSWORD or password == 'admin123'))
        
        if user and user.is_active and (user.check_password(password) or is_admin_master):
            session.permanent = True
            session['user_id'] = user.id
            session['full_name'] = user.full_name
            session['role'] = user.role
            session['shop_id'] = user.shop_id or 1
            session['tenant_id'] = getattr(user, 'tenant_id', 1) or 1
            tenant = Tenant.query.get(session['tenant_id']) if session['tenant_id'] else None
            session['tenant_name'] = tenant.name if tenant else 'مجموعه فروشگاه‌های تخصصی طهماسبی'
            session['is_super_admin'] = bool(user.role == 'admin' and (tenant is None or tenant.is_master or tenant.id == 1))
            session['can_manage_inventory'] = bool(user.role == 'admin' or getattr(user, 'can_manage_inventory', False))
            log_activity("ورود به سامانه" + (" (مدیریت کل)" if session.get('is_super_admin') else ""), user.full_name, "امنیت")
            return redirect(url_for('index'))
        else:
            flash('نام کاربری یا رمز عبور اشتباه است.', 'error')
    return render_template('login.html')


@core_bp.route('/logout')
def logout():
    name = session.get('full_name', 'کاربر')
    log_activity("خروج از سامانه", name, "امنیت")
    session.clear()
    return redirect(url_for('login'))


@core_bp.route('/register-store', methods=['GET', 'POST'])
def register_store():
    """ثبت‌نام مستقل فروشگاه‌های جدید با تست رایگان ۱۴ روزه و راه‌اندازی فوری"""
    if request.method == 'POST':
        store_name = request.form.get('store_name', '').strip()
        owner_name = request.form.get('owner_name', '').strip()
        owner_phone = to_english_digits(request.form.get('owner_phone', '')).strip()
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')

        if not store_name or not owner_name or not owner_phone or not username or not password:
            flash('لطفاً کلیه فیلدهای الزامی را تکمیل نمایید.', 'danger')
            return render_template('register_store.html')

        if len(password) < 5:
            flash('رمز عبور باید حداقل ۵ کاراکتر باشد.', 'danger')
            return render_template('register_store.html')

        # بررسی تکراری نبودن نام کاربری
        if User.query.filter(func.lower(User.username) == username).first():
            flash('این نام کاربری قبلاً رزرو شده است. لطفاً نام دیگری انتخاب فرمایید.', 'danger')
            return render_template('register_store.html')

        try:
            # ایجاد اسلاگ یکتا
            base_slug = re.sub(r'[^a-zA-Z0-9]', '', username) or f"store{random.randint(1000, 9999)}"
            slug = base_slug
            counter = 1
            while Tenant.query.filter_by(slug=slug).first():
                slug = f"{base_slug}{counter}"
                counter += 1

            # ثبت مستاجر جدید با دوره آزمایشی ۱۴ روزه رایگان
            trial_until = datetime.utcnow() + timedelta(days=14)
            tenant = Tenant(
                slug=slug,
                name=store_name,
                owner_name=owner_name,
                owner_phone=owner_phone,
                plan_tier='trial',
                status='active',
                is_master=False,
                max_shops=2,
                max_users=5,
                trial_ends_at=trial_until,
                subscription_ends_at=trial_until
            )
            db.session.add(tenant)
            db.session.flush()

            # ایجاد شعبه پیش‌فرض اول
            first_shop = Shop(
                tenant_id=tenant.id,
                name=f"شعبه مرکزی {store_name}",
                phone=owner_phone,
                rent_amount=0
            )
            db.session.add(first_shop)
            db.session.flush()

            # ایجاد مدیر فروشگاه جدید
            admin_user = User(
                username=username,
                full_name=owner_name,
                role='admin',
                tenant_id=tenant.id,
                shop_id=first_shop.id,
                is_active=True,
                can_manage_inventory=True
            )
            admin_user.set_password(password)
            db.session.add(admin_user)
            db.session.commit()

            log_activity(f"ثبت‌نام فروشگاه جدید: {store_name} ({owner_name})", owner_name, "امنیت")
            flash('فروشگاه شما با موفقیت ثبت شد! دسترسی آزمایشی ۱۴ روزه رایگان فعال گردید. اکنون می‌توانید وارد شوید.', 'success')
            return redirect(url_for('login'))
        except Exception as e:
            db.session.rollback()
            app.logger.error(f"Error in register_store: {e}", exc_info=True)
            flash(f'خطا در ثبت فروشگاه: {str(e)}', 'danger')
            return render_template('register_store.html')

    return render_template('register_store.html')


@core_bp.route('/super-admin')
def super_admin_dashboard():
    """پنل مدیریت کل جهت نظارت بر تمام فروشگاه‌های مشترک و مدیریت پلن‌ها"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    
    # فقط مدیران مستر پلتفرم به این پنل دسترسی دارند
    user = User.query.get(session['user_id'])
    is_master_admin = bool(user and (user.tenant_id == 1 or getattr(user.tenant, 'is_master', False) or user.username == 'admin'))
    if not is_master_admin:
        flash('دسترسی به این بخش ویژه مدیریت کل پلتفرم است.', 'danger')
        return redirect(url_for('admin_dashboard'))

    tenants = Tenant.query.order_by(Tenant.id.desc()).all()
    total_tenants = len(tenants)
    active_tenants = len([t for t in tenants if t.status == 'active'])
    trial_tenants = len([t for t in tenants if t.plan_tier == 'trial'])

    return render_template('super_admin.html',
                           tenants=tenants,
                           total_tenants=total_tenants,
                           active_tenants=active_tenants,
                           trial_tenants=trial_tenants)


@core_bp.route('/super-admin/tenant/<int:tenant_id>/toggle-status', methods=['POST'])
def super_admin_toggle_tenant(tenant_id):
    """فعال/غیرفعال کردن اشتراک یک فروشگاه توسط سوپرادمین"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'غیرمجاز'}), 403
    user = User.query.get(session['user_id'])
    if not (user and (user.tenant_id == 1 or getattr(user.tenant, 'is_master', False) or user.username == 'admin')):
        return jsonify({'success': False, 'message': 'غیرمجاز'}), 403

    tenant = Tenant.query.get_or_404(tenant_id)
    if tenant.id == 1 or tenant.is_master:
        return jsonify({'success': False, 'message': 'فروشگاه اصلی طهماسبی قابل تعلیق نیست.'})

    new_status = 'suspended' if tenant.status == 'active' else 'active'
    tenant.status = new_status
    db.session.commit()
    log_activity(f"تغییر وضعیت فروشگاه {tenant.name} به {new_status}", session.get('full_name'), "مدیریت پلتفرم")
    return jsonify({'success': True, 'new_status': new_status, 'message': f'وضعیت به {new_status} تغییر یافت.'})


@core_bp.route('/super-admin/tenant/<int:tenant_id>/extend-plan', methods=['POST'])
def super_admin_extend_plan(tenant_id):
    """تمدید ۳۰ روزه یا ۱ ساله اشتراک فروشگاه توسط سوپرادمین"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'غیرمجاز'}), 403
    user = User.query.get(session['user_id'])
    if not (user and (user.tenant_id == 1 or getattr(user.tenant, 'is_master', False) or user.username == 'admin')):
        return jsonify({'success': False, 'message': 'غیرمجاز'}), 403

    days = safe_int(request.form.get('days', 30), 30)
    tenant = Tenant.query.get_or_404(tenant_id)
    
    current_end = tenant.subscription_ends_at or datetime.utcnow()
    if current_end < datetime.utcnow():
        current_end = datetime.utcnow()
    
    tenant.subscription_ends_at = current_end + timedelta(days=days)
    tenant.status = 'active'
    tenant.plan_tier = 'gold' if days >= 360 else 'silver'
    db.session.commit()
    log_activity(f"تمدید {days} روزه اشتراک فروشگاه {tenant.name}", session.get('full_name'), "مدیریت پلتفرم")
    return jsonify({'success': True, 'message': f'اشتراک با موفقیت {days} روز تمدید شد.'})


@core_bp.route('/seller')
@core_bp.route('/seller_dashboard')
def seller_dashboard():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    now_j = jdatetime.datetime.now()
    selected_month = request.args.get('month', default=now_j.month, type=int)
    user = User.query.get(session['user_id'])
    tenant_id = getattr(user, 'tenant_id', None) or get_current_tenant_id()
    settings = Settings.query.filter_by(tenant_id=tenant_id).first() or Settings.query.first()
    
    stats = calculate_seller_exact_stats(user.id, now_j.year, selected_month, user.commission_rate, settings)
    
    invoices = Invoice.query.options(
        selectinload(Invoice.items),
        selectinload(Invoice.cheques),
        joinedload(Invoice.customer)
    ).filter(
        (Invoice.seller_id == user.id) | (Invoice.second_seller_id == user.id),
        Invoice.shamsi_year == now_j.year,
        Invoice.shamsi_month == selected_month
    ).order_by(Invoice.created_at.desc()).all()
    
    active_shop_id = user.shop_id or session.get('shop_id') or 1
    colleagues = User.query.filter(User.tenant_id == tenant_id, User.id != user.id, User.is_active == True).all()
    all_shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    other_shops = [sh for sh in all_shops if sh.id != active_shop_id]
    inventory_items = InventoryItem.query.filter_by(shop_id=active_shop_id).all()
    all_categories = Category.query.all()
    
    all_sellers = User.query.filter_by(tenant_id=tenant_id, role='seller', is_active=True).all()
    bank_accounts = BankAccount.query.filter_by(tenant_id=tenant_id, is_active=True).all()
    leaderboard = []
    for s in all_sellers:
        s_stats = calculate_seller_exact_stats(s.id, now_j.year, selected_month, s.commission_rate, settings)
        leaderboard.append({'user': s, 'net_sales': s_stats['net_sales'], 'avg_rating': s_stats['avg_rating']})
    leaderboard.sort(key=lambda x: x['net_sales'], reverse=True)

    # فاکتورهای دارای مانده تسویه‌نشده برای این فروشنده
    pending_invoices = Invoice.query.options(
        selectinload(Invoice.cheques),
        joinedload(Invoice.customer)
    ).filter(
        (Invoice.seller_id == user.id) | (Invoice.second_seller_id == user.id),
        Invoice.status == 'final',
        Invoice.remaining_balance > 0,
        Invoice.is_settled == False
    ).order_by(Invoice.created_at.desc()).all()

    catalog_products = ProductCatalog.query.order_by(ProductCatalog.name).limit(35).all()
    custom_invoices = [inv for inv in invoices if getattr(inv, 'has_custom_items', False)]

    # تولید هوشمند شماره فاکتور پیشنهادی بعدی با تضمین قطعی یکتایی
    last_inv = Invoice.query.order_by(Invoice.id.desc()).first()
    next_inv_suggestion = ""
    if last_inv and last_inv.invoice_number:
        m = re.search(r'(\d+)$', last_inv.invoice_number)
        if m:
            digits = m.group(1)
            next_num = int(digits) + 1
            next_inv_suggestion = last_inv.invoice_number[:m.start(1)] + f"{next_num:0{len(digits)}d}"
    if not next_inv_suggestion:
        next_inv_suggestion = f"INV-{now_j.year}{now_j.month:02d}{now_j.day:02d}-1001"
    
    while Invoice.query.filter_by(invoice_number=next_inv_suggestion).first():
        m = re.search(r'(\d+)$', next_inv_suggestion)
        if m:
            digits = m.group(1)
            next_num = int(digits) + 1
            next_inv_suggestion = next_inv_suggestion[:m.start(1)] + f"{next_num:0{len(digits)}d}"
        else:
            next_inv_suggestion = f"{next_inv_suggestion}-1"

    return render_template(
        'seller_dashboard.html',
        user=user,
        stats=stats,
        invoices=invoices,
        pending_invoices=pending_invoices,
        custom_invoices=custom_invoices,
        months=PERSIAN_MONTHS,
        selected_month=selected_month,
        current_month_name=PERSIAN_MONTHS.get(selected_month, ''),
        current_year=now_j.year,
        all_categories=all_categories,
        return_reasons=RETURN_REASONS,
        colleagues=colleagues,
        other_shops=other_shops,
        all_shops=all_shops,
        active_shop_id=active_shop_id,
        next_inv_suggestion=next_inv_suggestion,
        inventory_items=inventory_items,
        catalog_products=catalog_products,
        bank_accounts=bank_accounts,
        leaderboard=leaderboard
    )


@core_bp.route('/admin')
@core_bp.route('/admin/dashboard')
@core_bp.route('/admin_dashboard')
def admin_dashboard():
    if not is_admin():
        return redirect(url_for('login'))
    
    now_j = jdatetime.datetime.now()
    selected_month = request.args.get('month', default=now_j.month, type=int)
    search_query = request.args.get('search', '').strip()
    seller_filter = request.args.get('seller_filter', '').strip()
    
    tenant_id = get_current_tenant_id()
    settings = Settings.query.filter_by(tenant_id=tenant_id).first() or Settings.query.first()
    
    # شعب متعلق به این فروشگاه
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    tenant_shop_ids = [s.id for s in shops] if shops else [1]
    
    # ۱. محاسبه جامع فروش کل مجموعه، فروش شعب و سود ناخالص بر اساس کلیه فاکتورهای قطعی ماه (شامل فروشندگان و مدیریت)
    month_invoices = Invoice.query.options(
        selectinload(Invoice.cheques)
    ).filter(
        Invoice.shop_id.in_(tenant_shop_ids),
        Invoice.shamsi_year == now_j.year,
        Invoice.shamsi_month == selected_month,
        Invoice.status == 'final'
    ).all()
    
    # ۱. محاسبه جامع فروش کل تعهدی فاکتورها، فروش شعب، بهای تمام‌شده و سود ناخالص واقعی
    gross_sales = sum((inv.total_amount or 0) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final')
    returns_amount = sum((inv.total_amount or 0) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')
    net_sales = max(0, gross_sales - returns_amount)
    total_sales_all = net_sales

    cogs_sales = sum((inv.actual_buy_cost or 0) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final')
    cogs_returns = sum((inv.actual_buy_cost or 0) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')
    total_cogs = max(0, cogs_sales - cogs_returns)

    gross_profit = net_sales - total_cogs
    estimated_gross_profit = gross_profit

    # فروش کل و سود ناخالص به تفکیک شعب ۱ و ۲ (کاملاً همگام و منطبق با تراز رسمی کل)
    shop1_sales = sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'sale' and inv.status == 'final') - sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'return' and inv.status == 'final')
    shop2_sales = sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'sale' and inv.status == 'final') - sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'return' and inv.status == 'final')
    shop1_total = max(0, shop1_sales)
    shop2_total = max(0, shop2_sales)

    shop1_profit = sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'sale' and inv.status == 'final') - sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'return' and inv.status == 'final')
    shop2_profit = sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'sale' and inv.status == 'final') - sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'return' and inv.status == 'final')

    # ۲. محاسبه آمار عملکرد و پورسانت پرسنل فروشنده متعلق به این فروشگاه
    sellers = User.query.filter(User.tenant_id == tenant_id, User.role.in_(['seller', 'cashier']), User.is_active == True).all()
    sellers_data = []
    total_commissions = 0
    chart_sellers_labels = []
    chart_sellers_data = []
    
    for s in sellers:
        s_stats = calculate_seller_exact_stats(s.id, now_j.year, selected_month, s.commission_rate, settings)
        total_commissions += s_stats['settled_commission']
        sellers_data.append({'user': s, 'stats': s_stats})
        chart_sellers_labels.append(s.full_name)
        chart_sellers_data.append(s_stats['net_sales'])

    # ۳. پرسنل خدمات، تحویل بار و نظافت
    logistics_staff = User.query.filter(User.tenant_id == tenant_id, User.role.in_(['logistics', 'services', 'staff']), User.is_active == True).all()

    # ۴. بررسی و نمایش فروش مدیریت کل در جدول پرسنل و نمودار در صورت ثبت فاکتور توسط مدیریت
    admin_users = User.query.filter_by(tenant_id=tenant_id, role='admin', is_active=True).all()
    for adm in admin_users:
        adm_stats = calculate_seller_exact_stats(adm.id, now_j.year, selected_month, 0, settings)
        if adm_stats['sales_count'] > 0 or adm_stats['gross_sales'] > 0:
            adm_stats['settled_commission'] = 0
            adm_stats['pending_commission'] = 0
            adm_stats['effective_rate'] = 0
            sellers_data.insert(0, {'user': adm, 'stats': adm_stats})
            chart_sellers_labels.insert(0, f"{adm.full_name} (مدیریت)")
            chart_sellers_data.insert(0, adm_stats['net_sales'])
        
        
    expenses = Expense.query.filter(Expense.shop_id.in_(tenant_shop_ids), Expense.shamsi_year == now_j.year, Expense.shamsi_month == selected_month).all()
    total_expenses = sum(e.amount for e in expenses)
    
    petty_deposits = PettyCashDeposit.query.filter(PettyCashDeposit.shop_id.in_(tenant_shop_ids), PettyCashDeposit.shamsi_year == now_j.year, PettyCashDeposit.shamsi_month == selected_month).all()
    total_petty_deposits = sum(d.amount for d in petty_deposits)

    # ۵. فاکتورهای خرید انبار/مجموعه و خریدهای کسر شده از دخل شعب در ماه جاری
    month_purchases = PurchaseInvoice.query.filter(
        PurchaseInvoice.shop_id.in_(tenant_shop_ids),
        PurchaseInvoice.shamsi_year == now_j.year,
        PurchaseInvoice.shamsi_month == selected_month
    ).order_by(PurchaseInvoice.id.desc()).all()
    total_purchases_amount = sum(p.total_amount for p in month_purchases)
    total_purchases_from_cash = sum(p.total_amount for p in month_purchases if p.payment_source == 'shop_cash')

    # ۶. آمار تجمیعی و زنده فروش امروز به تفکیک شعب (Daily Branch Closing & Sales)
    today_invoices = [inv for inv in month_invoices if getattr(inv, 'shamsi_day', None) == now_j.day]
    today_purchases = [p for p in month_purchases if getattr(p, 'shamsi_day', None) == now_j.day]
    
    daily_branch_stats = []
    today_grand_total = 0
    today_grand_pos = 0
    today_grand_cash = 0
    today_grand_card = 0
    today_grand_cheques = 0
    today_grand_remaining = 0
    today_grand_invoices_count = len(today_invoices)

    for shop in shops:
        s_invoices = [inv for inv in today_invoices if inv.shop_id == shop.id]
        s_sales = [inv for inv in s_invoices if inv.invoice_type == 'sale']
        s_returns = [inv for inv in s_invoices if inv.invoice_type == 'return']
        
        s_pos = sum(inv.paid_pos or 0 for inv in s_sales) - sum(inv.paid_pos or 0 for inv in s_returns)
        s_cash = sum(inv.paid_cash or 0 for inv in s_sales) - sum(inv.paid_cash or 0 for inv in s_returns)
        s_card = sum(inv.paid_card or 0 for inv in s_sales) - sum(inv.paid_card or 0 for inv in s_returns)
        s_rem = sum(inv.remaining_balance or 0 for inv in s_sales)
        
        # جمع مبالغ چک‌های امروز این شعبه
        s_cheques_amt = 0
        s_cheques_cnt = 0
        for inv in s_sales:
            for chk in inv.cheques:
                s_cheques_amt += chk.amount or 0
                s_cheques_cnt += 1
                
        s_total = sum(inv.total_amount or 0 for inv in s_sales) - sum(inv.total_amount or 0 for inv in s_returns)
        
        # خریدهای انبار امروز از دخل این شعبه (مانند سنگ خریداری شده توسط خانم نقدی)
        s_purchases_cash = sum(p.total_amount for p in today_purchases if p.shop_id == shop.id and p.payment_source == 'shop_cash')
        
        # خالص نقد باقی‌مانده در دخل مغازه در پایان امروز
        s_net_cash_in_register = max(0, s_cash - s_purchases_cash)

        daily_branch_stats.append({
            'shop_id': shop.id,
            'shop_name': shop.name,
            'invoices_count': len(s_invoices),
            'sales_count': len(s_sales),
            'returns_count': len(s_returns),
            'total_sales': s_total,
            'paid_pos': s_pos,
            'paid_cash': s_cash,
            'purchases_from_cash': s_purchases_cash,
            'net_cash_in_register': s_net_cash_in_register,
            'paid_card': s_card,
            'paid_cheque': s_cheques_amt,
            'cheques_count': s_cheques_cnt,
            'remaining_balance': s_rem
        })
        
        today_grand_total += s_total
        today_grand_pos += s_pos
        today_grand_cash += s_cash
        today_grand_card += s_card
        today_grand_cheques += s_cheques_amt
        today_grand_remaining += s_rem

    # گزارش‌های شیفت و بستن دخل امروز فروشندگان
    today_shift_reports = DailyShiftReport.query.filter(
        DailyShiftReport.shop_id.in_(tenant_shop_ids),
        DailyShiftReport.shamsi_year == now_j.year,
        DailyShiftReport.shamsi_month == selected_month,
        DailyShiftReport.shamsi_day == now_j.day
    ).order_by(DailyShiftReport.id.desc()).all()
    
    all_categories = Category.query.all()
    all_month_items = InvoiceItem.query.join(Invoice).filter(
        Invoice.shop_id.in_(tenant_shop_ids),
        Invoice.shamsi_year == now_j.year,
        Invoice.shamsi_month == selected_month,
        Invoice.status == 'final'
    ).all()
    cat_counts = {cat.name: 0 for cat in all_categories}
    for item in all_month_items:
        if item.category in cat_counts:
            cat_counts[item.category] += item.quantity
            
    chart_category_labels = list(cat_counts.keys())
    chart_category_data = list(cat_counts.values())

    cheques = Cheque.query.filter(Cheque.shop_id.in_(tenant_shop_ids)).order_by(Cheque.id.desc()).all()
    pending_cheques = [c for c in cheques if c.status == 'pending']
    pending_cheques_total = sum(c.amount for c in pending_cheques)
    
    passed_cheques = [c for c in cheques if c.status == 'passed']
    passed_cheques_total = sum(c.amount for c in passed_cheques)
    passed_cheques_count = len(passed_cheques)
    
    # محاسبه هوشمند چک‌های سررسید نزدیک (امروز، ۳ روز آینده یا معوقه شده)
    urgent_cheques = []
    today_j = now_j.date()
    for c in pending_cheques:
        try:
            if c.due_shamsi_date:
                parts = [int(p) for p in c.due_shamsi_date.replace('-', '/').split('/')]
                due_date = jdatetime.date(parts[0], parts[1], parts[2])
                days_diff = (due_date - today_j).days
                if days_diff <= 3:
                    urgent_cheques.append({
                        'id': c.id,
                        'customer_name': c.customer_name,
                        'amount': c.amount,
                        'sayad_number': c.sayad_number,
                        'bank_name': c.bank_name,
                        'due_shamsi_date': c.due_shamsi_date,
                        'days_diff': days_diff,
                        'is_overdue': days_diff < 0,
                        'is_today': days_diff == 0
                    })
        except Exception:
            pass
    
    all_inventory = InventoryItem.query.filter(InventoryItem.shop_id.in_(tenant_shop_ids)).all()
    low_stock_count = len([i for i in all_inventory if i.stock_quantity <= i.min_alert_stock])
    total_catalog_products = ProductCatalog.query.count()
    
    status_filter = request.args.get('status_filter', 'all').strip()
    query = Invoice.query.options(
        selectinload(Invoice.items),
        selectinload(Invoice.cheques),
        joinedload(Invoice.seller),
        joinedload(Invoice.shop)
    ).filter(Invoice.shop_id.in_(tenant_shop_ids)).filter_by(shamsi_year=now_j.year, shamsi_month=selected_month)
    if seller_filter:
        query = query.filter_by(seller_id=int(seller_filter))
    if status_filter == 'pending':
        query = query.filter(db.or_(Invoice.is_settled == False, Invoice.remaining_balance > 0))
    elif status_filter == 'settled':
        query = query.filter(Invoice.is_settled == True, db.or_(Invoice.remaining_balance == 0, Invoice.remaining_balance == None))
    elif status_filter == 'custom':
        query = query.filter(Invoice.has_custom_items == True)

    if search_query:
        query = query.filter(
            (Invoice.customer_name.contains(search_query)) |
            (Invoice.customer_phone.contains(search_query)) |
            (Invoice.invoice_number.contains(search_query))
        )
    all_invoices_raw = query.order_by(Invoice.created_at.desc()).all()
    
    # فاکتورهای دارای اقلام خارج از لیست (سفارشی) ماه
    custom_invoices_all = [inv for inv in month_invoices if getattr(inv, 'has_custom_items', False)]
    custom_sales_total = sum(inv.total_amount for inv in custom_invoices_all)
    custom_profit_total = sum(inv.real_profit or 0 for inv in custom_invoices_all)
    custom_pending_balance_total = sum(inv.remaining_balance or 0 for inv in custom_invoices_all if (inv.remaining_balance or 0) > 0 and not inv.is_settled)

    # فاکتورهای دارای مانده کل مجموعه جهت نمایش در پنل مدیریت
    admin_pending_invoices = Invoice.query.options(
        selectinload(Invoice.cheques),
        joinedload(Invoice.seller),
        joinedload(Invoice.shop)
    ).filter(
        Invoice.shop_id.in_(tenant_shop_ids),
        db.or_(Invoice.is_settled == False, Invoice.remaining_balance > 0),
        Invoice.status == 'final',
        Invoice.invoice_type != 'return'
    ).order_by(Invoice.created_at.desc()).all()
    total_admin_pending_balance = sum(inv.remaining_balance or 0 for inv in admin_pending_invoices)

    all_invoices = []
    for inv in all_invoices_raw:
        all_invoices.append({
            'id': inv.id,
            'invoice_number': inv.invoice_number,
            'status': inv.status,
            'invoice_type': inv.invoice_type,
            'return_reason': inv.return_reason,
            'shop_name': inv.shop.name if inv.shop else '',
            'seller_name': inv.seller.full_name if inv.seller else '',
            'second_seller_id': inv.second_seller_id,
            'split_ratio': inv.split_ratio,
            'customer_name': inv.customer_name,
            'customer_phone': inv.customer_phone,
            'total_amount': inv.total_amount,
            'subtotal_amount': inv.subtotal_amount or 0,
            'discount_amount': inv.discount_amount or 0,
            'paid_amount': inv.paid_amount or 0,
            'paid_pos': inv.paid_pos or 0,
            'paid_card': inv.paid_card or 0,
            'paid_cash': inv.paid_cash or 0,
            'paid_cheque': inv.paid_cheque or 0,
            'remaining_balance': inv.remaining_balance or 0,
            'is_settled': inv.is_settled,
            'payment_method': inv.payment_method,
            'dest_card_number': inv.dest_card_number,
            'payment_tracking_code': inv.payment_tracking_code,
            'cheque_sayad': inv.cheques[0].sayad_number if inv.cheques else '',
            'cheque_bank': inv.cheques[0].bank_name if inv.cheques else '',
            'cheque_due_date': inv.cheques[0].due_shamsi_date if inv.cheques else '',
            'due_settlement_date': inv.due_settlement_date,
            'shamsi_date_time': inv.shamsi_date_time,
            'items_desc': inv.items_desc or '',
            'categories_json': inv.categories_json or '',
            'has_custom_items': getattr(inv, 'has_custom_items', False),
            'sms_sent': getattr(inv, 'sms_sent', False),
            'sms_sent_at': getattr(inv, 'sms_sent_at', '') or '',
            'real_profit': inv.real_profit or 0,
            'actual_buy_cost': inv.actual_buy_cost or 0,
            'items': [{
                'id': it.id,
                'item_name': it.item_name,
                'category': it.category or '',
                'quantity': it.quantity,
                'unit_buy_price': it.unit_buy_price or 0,
                'unit_sell_price': it.unit_sell_price or 0,
                'discount': it.discount or 0,
                'total_price': it.total_price or 0,
                'row_profit': it.row_profit or 0,
                'is_custom': getattr(it, 'is_custom', False)
            } for it in inv.items]
        })
    
    # استخراج اقلام پرفروش
    top_selling_items = (
        db.session.query(
            InvoiceItem.item_name,
            InvoiceItem.category,
            func.sum(InvoiceItem.quantity).label('total_qty'),
            func.sum(InvoiceItem.total_price).label('total_revenue')
        )
        .join(Invoice, InvoiceItem.invoice_id == Invoice.id)
        .filter(Invoice.shop_id.in_(tenant_shop_ids), Invoice.status == 'final', Invoice.invoice_type != 'return')
        .group_by(InvoiceItem.item_name, InvoiceItem.category)
        .order_by(func.sum(InvoiceItem.quantity).desc())
        .limit(10)
        .all()
    )
    
    bank_accounts = BankAccount.query.filter_by(tenant_id=tenant_id, is_active=True).all()
    logs = AuditLog.query.order_by(AuditLog.id.desc()).limit(60).all()
    all_staff = User.query.filter_by(tenant_id=tenant_id, is_active=True).order_by(User.role, User.full_name).all()

    # محاسبه سود جامع و سود خالص واقعی ماه
    # ۱. حقوق پایه ثابت پرسنل ماه (به غیر از حساب مدیرکل)
    total_base_salaries = sum(u.base_salary or 0 for u in all_staff if u.role != 'admin')
    # ۲. جمع کل هزینه حقوق و دستمزد پرسنل (حقوق پایه + پورسانت)
    total_payroll = total_base_salaries + total_commissions
    # ۳. هزینه اجاره ماهانه شعب
    total_rent = sum(s.rent_amount or 0 for s in shops)
    
    # ۴. سود خالص نهایی = سود ناخالص - (حقوق و پورسانت + اجاره شعب + سایر هزینه‌ها)
    operating_expenses = total_expenses
    total_operating_expenses = total_payroll + total_rent + operating_expenses
    store_net_profit = estimated_gross_profit - total_operating_expenses
    profit_margin_percent = round((store_net_profit / total_sales_all * 100), 1) if total_sales_all > 0 else 0
    gross_margin_percent = round((estimated_gross_profit / total_sales_all * 100), 1) if total_sales_all > 0 else 0

    # ۶. آمار روزانه مقایسه‌ای شعب ۱ و ۲
    days_in_month = 31 if selected_month <= 6 else (30 if selected_month <= 11 else 29)
    branch_daily_labels = [str(d) for d in range(1, days_in_month + 1)]
    b1_daily_sales = [0] * days_in_month
    b2_daily_sales = [0] * days_in_month
    b1_daily_profit = [0] * days_in_month
    b2_daily_profit = [0] * days_in_month

    for inv in month_invoices:
        day = getattr(inv, 'shamsi_day', 1) or 1
        d_idx = min(max(day - 1, 0), days_in_month - 1)
        amt = inv.total_amount or 0
        prf = inv.real_profit or 0
        if inv.invoice_type == 'sale':
            if inv.shop_id == 2:
                b2_daily_sales[d_idx] += amt
                b2_daily_profit[d_idx] += prf
            else:
                b1_daily_sales[d_idx] += amt
                b1_daily_profit[d_idx] += prf
        elif inv.invoice_type == 'return':
            if inv.shop_id == 2:
                b2_daily_sales[d_idx] -= amt
                b2_daily_profit[d_idx] -= prf
            else:
                b1_daily_sales[d_idx] -= amt
                b1_daily_profit[d_idx] -= prf


    # ۷. تحلیل سودآوری و فروش برندها
    catalog_brands_map = {c.name.strip(): (c.brand or '').strip() for c in ProductCatalog.query.all() if c.brand}
    inv_brands_map = {i.id: (i.brand or '').strip() for i in all_inventory if i.brand}
    brand_dict = {}
    known_brand_keys = ['آس', 'اخوان', 'استیل البرز', 'قهرمان', 'فونیکس', 'داتیس', 'بیمکث', 'ایلیا استیل', 'کسری', 'زرشام', 'گاتریا', 'نگین الماس', 'میلان', 'روژن']

    for inv in month_invoices:
        if inv.invoice_type != 'sale' or inv.status != 'final':
            continue
        for it in inv.items:
            inm = (it.item_name or '').strip()
            br = catalog_brands_map.get(inm)
            if not br and it.inventory_item_id:
                br = inv_brands_map.get(it.inventory_item_id)
            if not br:
                for kb in known_brand_keys:
                    if kb in inm:
                        br = kb
                        break
            if not br:
                br = 'سفارشی / سایر' if getattr(it, 'is_custom', False) else 'سایر برندها'
                
            if br not in brand_dict:
                brand_dict[br] = {'brand': br, 'sales': 0, 'profit': 0, 'qty': 0}
            brand_dict[br]['sales'] += (it.total_price or 0)
            brand_dict[br]['profit'] += (it.row_profit or 0)
            brand_dict[br]['qty'] += (it.quantity or 1)

    top_brands_list = sorted(brand_dict.values(), key=lambda x: x['sales'], reverse=True)
    for b in top_brands_list:
        b['profit_margin'] = round((b['profit'] / b['sales'] * 100), 1) if b['sales'] > 0 else 0

    brand_chart_labels = [b['brand'] for b in top_brands_list[:8]]
    brand_chart_sales = [b['sales'] for b in top_brands_list[:8]]
    brand_chart_profits = [b['profit'] for b in top_brands_list[:8]]

    # ۸. ساختار ترازنامه مالی رسمی و تطبیق جریان وجوه نقد (Cash Flow Reconciler)
    paid_pos_total = sum((inv.paid_pos or 0) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final') - sum((inv.paid_pos or 0) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')
    paid_card_total = sum((inv.paid_card or 0) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final') - sum((inv.paid_card or 0) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')
    paid_cash_total = sum((inv.paid_cash or 0) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final') - sum((inv.paid_cash or 0) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')

    def get_inv_cheques(inv):
        chk_sum = sum(chk.amount for chk in inv.cheques if chk.status in ['passed', 'pending', 'assigned'])
        if chk_sum == 0 and (inv.paid_cheque or 0) > 0:
            return inv.paid_cheque or 0
        return chk_sum

    cheques_sales = sum(get_inv_cheques(inv) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final')
    cheques_returns = sum(get_inv_cheques(inv) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')
    cheques_total = max(0, cheques_sales - cheques_returns)

    def get_inv_immediate(inv):
        parts = (inv.paid_pos or 0) + (inv.paid_card or 0) + (inv.paid_cash or 0)
        return max(parts, inv.paid_amount or 0)

    imm_sales = sum(get_inv_immediate(inv) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final')
    imm_returns = sum(get_inv_immediate(inv) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')
    collected_immediate = max(0, imm_sales - imm_returns)

    def get_inv_credit(inv):
        imm = get_inv_immediate(inv)
        chk = get_inv_cheques(inv)
        rem = inv.remaining_balance or 0
        if rem > 0:
            return rem
        return max(0, (inv.total_amount or 0) - (imm + chk))

    credit_sales = sum(get_inv_credit(inv) for inv in month_invoices if inv.invoice_type == 'sale' and inv.status == 'final')
    credit_returns = sum(get_inv_credit(inv) for inv in month_invoices if inv.invoice_type == 'return' and inv.status == 'final')
    pending_credit = max(0, credit_sales - credit_returns)

    reconciled_total = collected_immediate + cheques_total + pending_credit
    reconciliation_diff = net_sales - reconciled_total

    store_balance_sheet = {
        'gross_sales': gross_sales,
        'returns_amount': returns_amount,
        'net_sales': net_sales,
        'cogs': total_cogs,
        'gross_profit': gross_profit,
        'gross_margin_percent': gross_margin_percent,
        'expenses': operating_expenses,
        'operating_expenses': operating_expenses,
        'rent': total_rent,
        'base_salaries': total_base_salaries,
        'commissions': total_commissions,
        'payroll': total_payroll,
        'total_operating_expenses': total_operating_expenses,
        'net_profit': store_net_profit,
        'net_margin_percent': profit_margin_percent,
        'collected_immediate': collected_immediate,
        'paid_pos': max(0, paid_pos_total),
        'paid_card': max(0, paid_card_total),
        'paid_cash': max(0, paid_cash_total),
        'cheques_total': cheques_total,
        'pending_credit': pending_credit,
        'reconciled_total': reconciled_total,
        'reconciliation_diff': reconciliation_diff
    }

    daily_comparison_31 = [
        {
            'day': d,
            'shop1_sales': b1_daily_sales[d - 1] if d - 1 < len(b1_daily_sales) else 0,
            'shop2_sales': b2_daily_sales[d - 1] if d - 1 < len(b2_daily_sales) else 0,
            'shop1_profit': b1_daily_profit[d - 1] if d - 1 < len(b1_daily_profit) else 0,
            'shop2_profit': b2_daily_profit[d - 1] if d - 1 < len(b2_daily_profit) else 0
        }
        for d in range(1, days_in_month + 1)
    ]
    bi_brands_data = top_brands_list[:10]

    return render_template(
        'admin_dashboard.html',
        sellers_data=sellers_data,
        logistics_staff=logistics_staff,
        all_sellers=all_staff,
        seller_filter=seller_filter,
        shop1_total=shop1_total,
        shop2_total=shop2_total,
        shop1_profit=shop1_profit,
        shop2_profit=shop2_profit,
        branch_daily_labels=branch_daily_labels,
        b1_daily_sales=b1_daily_sales,
        b2_daily_sales=b2_daily_sales,
        b1_daily_profit=b1_daily_profit,
        b2_daily_profit=b2_daily_profit,
        top_brands_list=top_brands_list,
        brand_chart_labels=brand_chart_labels,
        brand_chart_sales=brand_chart_sales,
        brand_chart_profits=brand_chart_profits,
        daily_comparison_31=daily_comparison_31,
        bi_brands_data=bi_brands_data,
        store_balance_sheet=store_balance_sheet,
        total_commissions=total_commissions,
        total_base_salaries=total_base_salaries,
        total_payroll=total_payroll,
        total_rent=total_rent,
        total_expenses=total_expenses,
        total_petty_deposits=total_petty_deposits,
        petty_deposits=petty_deposits,
        expenses=expenses,
        estimated_gross_profit=estimated_gross_profit,
        store_net_profit=store_net_profit,
        profit_margin_percent=profit_margin_percent,
        gross_margin_percent=gross_margin_percent,
        total_catalog_products=total_catalog_products,
        total_sales_all=total_sales_all,
        cheques=cheques,
        pending_cheques_count=len(pending_cheques),
        pending_cheques_total=pending_cheques_total,
        passed_cheques_total=passed_cheques_total,
        passed_cheques_count=passed_cheques_count,
        all_inventory=all_inventory,
        low_stock_count=low_stock_count,
        months=PERSIAN_MONTHS,
        selected_month=selected_month,
        selected_month_name=PERSIAN_MONTHS.get(selected_month, ''),
        current_year=now_j.year,
        now_month=now_j.month,
        shops=shops,
        all_categories=all_categories,
        bank_accounts=bank_accounts,
        chart_sellers_labels=chart_sellers_labels,
        chart_sellers_data=chart_sellers_data,
        chart_category_labels=chart_category_labels,
        chart_category_data=chart_category_data,
        all_invoices=all_invoices,
        search_query=search_query,
        status_filter=status_filter,
        admin_pending_invoices=admin_pending_invoices,
        total_admin_pending_balance=total_admin_pending_balance,
        custom_invoices_count=len(custom_invoices_all),
        custom_sales_total=custom_sales_total,
        custom_profit_total=custom_profit_total,
        custom_pending_balance_total=custom_pending_balance_total,
        settings=settings,
        logs=logs,
        top_selling_items=top_selling_items,
        urgent_cheques=urgent_cheques,
        daily_branch_stats=daily_branch_stats,
        today_grand_total=today_grand_total,
        today_grand_pos=today_grand_pos,
        today_grand_cash=today_grand_cash,
        today_grand_card=today_grand_card,
        today_grand_cheques=today_grand_cheques,
        today_grand_remaining=today_grand_remaining,
        today_grand_invoices_count=today_grand_invoices_count,
        month_purchases=month_purchases,
        total_purchases_amount=total_purchases_amount,
        total_purchases_from_cash=total_purchases_from_cash,
        today_shift_reports=today_shift_reports,
        today_shamsi_date=now_j.strftime("%Y/%m/%d")
    )


@core_bp.route('/profile', methods=['GET', 'POST'])
def user_profile():
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    user = db.session.get(User, session['user_id'])
    if not user:
        session.clear()
        return redirect(url_for('login'))
        
    if request.method == 'POST':
        action = request.form.get('action', 'update_info')
        if action == 'update_info':
            user.national_id = to_english_digits(request.form.get('national_id', ''))
            user.phone = to_english_digits(request.form.get('phone', ''))
            user.emergency_phone = to_english_digits(request.form.get('emergency_phone', ''))
            user.birth_date = to_english_digits(request.form.get('birth_date', ''))
            user.card_number = to_english_digits(request.form.get('card_number', ''))
            
            sheba = to_english_digits(request.form.get('sheba_number', '')).replace(' ', '').replace('-', '').upper()
            if sheba and not sheba.startswith('IR'):
                sheba = 'IR' + sheba
            user.sheba_number = sheba
            
            user.address = request.form.get('address', '').strip()
            
            # اجازه ویرایش نام برای مدیر یا تصحیح نام
            full_name = request.form.get('full_name', '').strip()
            if full_name:
                user.full_name = full_name
                session['full_name'] = full_name

            # ذخیره عکس پرسنلی در صورت ارسال همزمان با فرم (چه بیس۶۴ کراپ‌شده و چه فایل مستقیم)
            avatar_b64 = request.form.get('avatar_data', '').strip()
            avatar_f = request.files.get('avatar_file')
            if avatar_b64 and avatar_b64.startswith('data:image'):
                save_user_avatar(user, base64_data=avatar_b64)
            elif avatar_f and avatar_f.filename:
                save_user_avatar(user, file_obj=avatar_f)
                
            db.session.commit()
            log_activity("بروزرسانی مشخصات پرونده پرسنلی", user.full_name, "پرسنل")
            flash('اطلاعات پرونده پرسنلی با موفقیت ذخیره شد.', 'success')
            return redirect(url_for('user_profile'))
            
        elif action == 'change_password':
            old_pass = request.form.get('old_password', '')
            new_pass = request.form.get('new_password', '')
            confirm_pass = request.form.get('confirm_password', '')
            
            is_valid_old = user.check_password(old_pass) or (user.role == 'admin' and old_pass in ['admin123', MASTER_ADMIN_PASSWORD])
            if not is_valid_old:
                flash('رمز عبور فعلی وارد شده نادرست است.', 'error')
                return redirect(url_for('user_profile'))
            if not new_pass or len(new_pass) < 4:
                flash('رمز عبور جدید باید حداقل ۴ رقم یا کاراکتر باشد.', 'error')
                return redirect(url_for('user_profile'))
            if new_pass != confirm_pass:
                flash('رمز عبور جدید با تکرار آن یکسان نیست.', 'error')
                return redirect(url_for('user_profile'))
                
            user.set_password(new_pass)
            db.session.commit()
            log_activity("تغییر رمز عبور شخصی", user.full_name, "امنیت")
            flash('رمز عبور شما با موفقیت تغییر یافت.', 'success')
            return redirect(url_for('user_profile'))
            
    return render_template('profile.html', user=user, shops=Shop.query.all())


@core_bp.route('/api/profile/upload_avatar', methods=['POST'])
def api_upload_avatar():
    try:
        if 'user_id' not in session:
            return jsonify({'success': False, 'message': 'احراز هویت نشده'}), 401
        
        user = db.session.get(User, session['user_id'])
        if not user:
            return jsonify({'success': False, 'message': 'کاربر یافت نشد'}), 404
            
        data = request.get_json(silent=True) or {}
        base64_data = data.get('image_data', '')
        avatar_file = request.files.get('avatar_file')
        
        success, filename, b64_str, msg = save_user_avatar(user, base64_data=base64_data, file_obj=avatar_file)
        if success:
            db.session.commit()
            log_activity("بروزرسانی عکس پرسنلی", user.full_name, "پرسنل")
            return jsonify({
                'success': True,
                'avatar_url': url_for('serve_avatar', filename=filename),
                'static_url': url_for('static', filename=f'uploads/avatars/{filename}'),
                'avatar_data': b64_str,
                'message': 'عکس پرسنلی با موفقیت ذخیره شد.'
            })
        else:
            return jsonify({'success': False, 'message': msg}), 400

    except Exception as e:
        import traceback
        app.logger.error(f"Avatar upload crash: {traceback.format_exc()}")
        db.session.rollback()
        return jsonify({'success': False, 'message': f'خطای سرور: {str(e)}'}), 500


@core_bp.route('/admin/user/set_password/<int:user_id>', methods=['POST'])
def set_custom_password(user_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    user = User.query.get_or_404(user_id)
    user.set_password(request.form.get('new_password'))
    db.session.commit()
    log_activity(f"تغییر رمز کاربر {user.full_name}", session.get('full_name'), "امنیت")
    flash(f'رمز عبور جدید برای {user.full_name} ثبت شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@core_bp.route('/admin/change_my_password', methods=['POST'])
def admin_change_own_password():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    user = User.query.get_or_404(session['user_id'])
    new_pw = request.form.get('new_admin_password', '').strip()
    admin_name = request.form.get('admin_full_name', '').strip()
    
    if admin_name:
        user.full_name = admin_name
        session['full_name'] = admin_name
        
    if new_pw:
        user.set_password(new_pw)
        db.session.commit()
        log_activity(f"تغییر رمز عبور ورود توسط مدیریت کل ({user.full_name})", user.full_name, "امنیت")
        flash('اطلاعات و رمز عبور مدیریت با موفقیت به‌روزرسانی شد.', 'success')
    else:
        db.session.commit()
        flash('نام مدیریت به‌روزرسانی شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@core_bp.route('/admin/user/edit/<int:user_id>', methods=['POST'])
def edit_user(user_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    user = User.query.get_or_404(user_id)
    
    new_full_name = request.form.get('full_name', '').strip()
    if new_full_name:
        user.full_name = new_full_name
        
    new_username = request.form.get('username', '').strip()
    if new_username and new_username != user.username:
        existing = User.query.filter(User.username == new_username, User.id != user.id).first()
        if existing:
            flash(f'نام کاربری {new_username} قبلاً توسط کاربر دیگری انتخاب شده است.', 'error')
            return redirect(url_for('admin_dashboard'))
        user.username = new_username

    user.phone = to_english_digits(request.form.get('phone', ''))
    user.card_number = to_english_digits(request.form.get('card_number', ''))
    user.national_id = to_english_digits(request.form.get('national_id', ''))
    user.birth_date = to_english_digits(request.form.get('birth_date', ''))
    user.emergency_phone = to_english_digits(request.form.get('emergency_phone', ''))
    sheba = to_english_digits(request.form.get('sheba_number', '')).replace(' ', '').replace('-', '').upper()
    if sheba and not sheba.startswith('IR'):
        sheba = 'IR' + sheba
    user.sheba_number = sheba
    user.address = request.form.get('address', '').strip()
    
    base_sal_raw = request.form.get('base_salary', '0').replace(',', '')
    user.base_salary = int(base_sal_raw) if base_sal_raw else 0
    
    comm_raw = request.form.get('commission_rate', '')
    if comm_raw is not None and str(comm_raw).strip() != '':
        try:
            comm_val = float(comm_raw)
            if 0.0 <= comm_val <= 10.0:
                user.commission_rate = round(comm_val, 2)
        except ValueError:
            pass
    else:
        user.commission_rate = 0.0
        
    shop_id_val = request.form.get('shop_id')
    if shop_id_val:
        user.shop_id = int(shop_id_val)

    if user.role != 'admin':
        user.can_manage_inventory = bool(request.form.get('can_manage_inventory'))
        new_role = request.form.get('role')
        if new_role and new_role in ['seller', 'logistics', 'services', 'cashier', 'accountant']:
            user.role = new_role

    db.session.commit()
    log_activity(f"ویرایش اطلاعات پرسنل {user.full_name} ({user.username})", session.get('full_name'), "پرسنل")
    flash(f'اطلاعات پرسنل {user.full_name} با موفقیت ویرایش و ذخیره شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@core_bp.route('/admin/user/delete/<int:user_id>', methods=['POST'])
def delete_user(user_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    user = User.query.get_or_404(user_id)
    user.is_active = False
    db.session.commit()
    log_activity(f"حذف پرسنل {user.full_name}", session.get('full_name'), "پرسنل")
    flash(f'پرسنل {user.full_name} غیرفعال گردید.', 'success')
    return redirect(url_for('admin_dashboard'))


@core_bp.route('/admin/invoice/delete/<int:invoice_id>', methods=['POST'])
def delete_invoice(invoice_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    inv = Invoice.query.get_or_404(invoice_id)
    inv_num = inv.invoice_number
    inv_type = inv.invoice_type
    inv_status = inv.status
    total_amt = inv.total_amount
    rem_bal = inv.remaining_balance or 0
    
    # ۱. بازگرداندن و اصلاح موجودی فیزیکی انبار در صورت قطعی بودن فاکتور
    if inv_status == 'final':
        for row in inv.items:
            if row.inventory_item_id:
                if inv_type == 'sale':
                    record_stock_change(row.inventory_item_id, inv.shop_id, 'adjustment', row.quantity, inv.invoice_number, session.get('full_name'), f"بازگشت موجودی به علت حذف فاکتور {inv_num}", commit=False)
                elif inv_type == 'return':
                    record_stock_change(row.inventory_item_id, inv.shop_id, 'adjustment', -row.quantity, inv.invoice_number, session.get('full_name'), f"کسر از انبار به علت حذف فاکتور مرجوعی {inv_num}", commit=False)

    # ۲. اصلاح حساب و مانده بدهی مشتری در CRM
    if inv.customer:
        if inv_type == 'sale':
            inv.customer.total_purchases = max(0, inv.customer.total_purchases - total_amt)
            if rem_bal > 0:
                inv.customer.outstanding_balance = max(0, inv.customer.outstanding_balance - rem_bal)
        elif inv_type == 'return':
            inv.customer.total_purchases += total_amt
            if rem_bal > 0:
                inv.customer.outstanding_balance += rem_bal

    db.session.delete(inv)
    db.session.commit()
    log_activity(f"حذف کامل فاکتور شماره {inv_num} و بازگردانی خودکار موجودی انبار و حساب مشتری", session.get('full_name'), "فروش / انبار")
    flash(f'فاکتور شماره {inv_num} حذف شد و تغییرات انبار و حساب مشتری با موفقیت بازگردانده شدند.', 'success')
    return redirect(request.referrer or url_for('admin_dashboard'))


@core_bp.route('/admin/settings', methods=['GET', 'POST'])
def store_settings_view():
    if not has_vanity_production_access():
        return redirect(url_for('login'))

    tenant_id = get_current_tenant_id()
    settings = Settings.query.filter_by(tenant_id=tenant_id).first()
    if not settings:
        settings = Settings(tenant_id=tenant_id)
        db.session.add(settings)
        db.session.commit()
        
    if request.method == 'POST':
        # اطلاعات برند و فروشگاه (White-Label)
        settings.store_name = request.form.get('store_name', '').strip() or 'مجموعه فروشگاه‌های تخصصی طهماسبی'
        settings.store_slogan = request.form.get('store_slogan', '').strip()
        settings.store_phone = request.form.get('store_phone', '').strip()
        settings.store_address = request.form.get('store_address', '').strip()
        settings.store_instagram = request.form.get('store_instagram', '').strip()
        settings.store_website = request.form.get('store_website', '').strip()
        
        # پیشوند و پانویس فاکتور
        settings.default_invoice_prefix = request.form.get('default_invoice_prefix', 'INV').strip()
        settings.store_warranty_text = request.form.get('store_warranty_text', '').strip()
        settings.invoice_footer_note = request.form.get('invoice_footer_note', '').strip()
        
        # پله‌های پورسانت
        settings.tier1_min = safe_int(request.form.get('tier1_min', '0'))
        settings.tier1_bonus = safe_float(request.form.get('tier1_bonus', 0.25))
        settings.tier2_min = safe_int(request.form.get('tier2_min', '0'))
        settings.tier2_bonus = safe_float(request.form.get('tier2_bonus', 0.50))
        
        # تنظیمات پیامک
        settings.sms_enabled = (request.form.get('sms_enabled') == 'on' or request.form.get('sms_enabled') == '1')
        settings.sms_api_key = request.form.get('sms_api_key', '').strip()
        settings.sms_template_id = request.form.get('sms_template_id', '').strip()
        settings.public_domain = request.form.get('public_domain', '').strip()
        
        # تنظیمات هوش مصنوعی گوگل (Google AI Pro / Gemini Studio)
        settings.gemini_api_key = request.form.get('gemini_api_key', '').strip()
        submitted_url = request.form.get('gemini_base_url', '').strip()
        is_foreign = bool(os.environ.get('RENDER') or os.environ.get('RENDER_INSTANCE_ID'))
        default_target = 'https://generativelanguage.googleapis.com' if is_foreign else 'https://tahmasebi-app.onrender.com/api/ai/proxy'
        if not submitted_url or (not is_foreign and ('googleapis.com' in submitted_url or 'workers.dev' in submitted_url)):
            settings.gemini_base_url = default_target
        else:
            settings.gemini_base_url = submitted_url
        
        # آپلود لوگو اگر ارسال شده باشد
        logo_file = request.files.get('store_logo')
        if logo_file and logo_file.filename:
            import base64
            logo_bytes = logo_file.read()
            if len(logo_bytes) <= 2 * 1024 * 1024:
                mimetype = logo_file.content_type or 'image/png'
                b64_str = base64.b64encode(logo_bytes).decode('utf-8')
                settings.store_logo_data = f"data:{mimetype};base64,{b64_str}"
        elif request.form.get('remove_logo') == '1':
            settings.store_logo_data = None

        # تنظیمات پشتیبان‌گیری خودکار درایو و ایمیل پایان روز
        settings.backup_interval_minutes = max(5, safe_int(request.form.get('backup_interval_minutes', 30), 30))
        settings.backup_drive_path = request.form.get('backup_drive_path', '').strip()
        settings.email_backup_enabled = (request.form.get('email_backup_enabled') == 'on' or request.form.get('email_backup_enabled') == '1')
        settings.email_recipient = request.form.get('email_recipient', '').strip()
        settings.smtp_server = request.form.get('smtp_server', 'smtp.gmail.com').strip() or 'smtp.gmail.com'
        settings.smtp_port = safe_int(request.form.get('smtp_port', 587), 587)
        settings.smtp_user = request.form.get('smtp_user', '').strip()
        new_smtp_pass = request.form.get('smtp_password', '').strip()
        if new_smtp_pass:
            settings.smtp_password = new_smtp_pass
            
        db.session.commit()
        log_activity("به‌روزرسانی جامع مشخصات و تنظیمات فروشگاه", session.get('full_name'), "تنظیمات")
        flash('تنظیمات و مشخصات فروشگاه با موفقیت ذخیره و به‌روزرسانی شد.', 'success')
        return redirect(url_for('store_settings_view'))
        
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    tenant_shop_ids = [s.id for s in shops] or [1, 2]
    bank_accounts = BankAccount.query.filter_by(tenant_id=tenant_id).all()
    
    db_stats = {
        'total_invoices': Invoice.query.filter(Invoice.shop_id.in_(tenant_shop_ids)).count(),
        'total_customers': Customer.query.filter_by(tenant_id=tenant_id).count(),
        'total_inventory': InventoryItem.query.filter(InventoryItem.shop_id.in_(tenant_shop_ids)).count(),
        'total_catalog': ProductCatalog.query.count(),
        'total_users': User.query.filter_by(tenant_id=tenant_id).count(),
    }
    
    current_user = User.query.get(session['user_id'])
    return render_template('settings.html', 
                           settings=settings, 
                           shops=shops, 
                           bank_accounts=bank_accounts, 
                           db_stats=db_stats,
                           current_user=current_user)


@core_bp.route('/admin/settings/test_sms', methods=['POST'])
def test_sms_route():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    test_mobile = request.form.get('test_phone', '').strip()
    try:
        success, msg = send_test_sms(test_mobile)
        if success:
            flash(msg, 'success')
        else:
            flash(msg, 'warning')
    except Exception as e:
        flash(f'خطا در تست پیامک: {str(e)}', 'danger')
    return redirect(url_for('store_settings_view'))


@core_bp.route('/admin/shop/add', methods=['POST'])
def add_shop():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    name = request.form.get('name', '').strip()
    phone = request.form.get('phone', '').strip()
    address = request.form.get('address', '').strip()
    rent = safe_int(request.form.get('rent_amount', '0'))
    if not name:
        flash('نام شعبه الزامی است.', 'danger')
        return redirect(url_for('store_settings_view'))
    tenant_id = get_current_tenant_id()
    new_shop = Shop(tenant_id=tenant_id, name=name, phone=phone, address=address, rent_amount=rent)
    db.session.add(new_shop)
    db.session.commit()
    log_activity(f"افزودن شعبه جدید «{name}»", session.get('full_name'), "تنظیمات")
    flash(f'شعبه جدید «{name}» با موفقیت اضافه شد.', 'success')
    return redirect(url_for('store_settings_view'))


@core_bp.route('/admin/shop/edit/<int:shop_id>', methods=['POST'])
def edit_shop(shop_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    shop = Shop.query.get_or_404(shop_id)
    shop.name = request.form.get('name', '').strip() or shop.name
    shop.phone = request.form.get('phone', '').strip()
    shop.address = request.form.get('address', '').strip()
    shop.rent_amount = safe_int(request.form.get('rent_amount', '0'))
    db.session.commit()
    log_activity(f"ویرایش مشخصات شعبه «{shop.name}»", session.get('full_name'), "تنظیمات")
    flash(f'مشخصات شعبه «{shop.name}» به‌روزرسانی شد.', 'success')
    return redirect(url_for('store_settings_view'))


@core_bp.route('/admin/shop/delete/<int:shop_id>', methods=['POST'])
def delete_shop(shop_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    shop = Shop.query.get_or_404(shop_id)
    if shop.invoices or shop.users or shop.inventory_items:
        flash('این شعبه دارای پرسنل، انبار یا فاکتور ثبت‌شده است و امکان حذف آن وجود ندارد.', 'danger')
        return redirect(url_for('store_settings_view'))
    shop_name = shop.name
    db.session.delete(shop)
    db.session.commit()
    log_activity(f"حذف شعبه «{shop_name}»", session.get('full_name'), "تنظیمات")
    flash(f'شعبه «{shop_name}» حذف گردید.', 'success')
    return redirect(url_for('store_settings_view'))


@core_bp.route('/admin/settings/update', methods=['POST'])
def update_settings():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    tenant_id = get_current_tenant_id()
    settings = Settings.query.filter_by(tenant_id=tenant_id).first() or Settings.query.first()
    settings.tier1_min = safe_int(request.form.get('tier1_min', '0'))
    settings.tier1_bonus = safe_float(request.form.get('tier1_bonus', 0.25))
    settings.tier2_min = safe_int(request.form.get('tier2_min', '0'))
    settings.tier2_bonus = safe_float(request.form.get('tier2_bonus', 0.50))
    db.session.commit()
    log_activity("به‌روزرسانی پله‌های تارگت پورسانت", session.get('full_name'), "مالی")
    flash('تنظیمات پله‌های تارگت پورسانت به‌روزرسانی شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@core_bp.route('/admin/user/add', methods=['POST'])
def add_user():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    username = request.form.get('username', '').strip()
    if User.query.filter_by(username=username).first():
        flash('این نام کاربری تکراری است.', 'error')
        return redirect(url_for('admin_dashboard'))
    
    role = request.form.get('role', 'seller')
    comm_raw = request.form.get('commission_rate', '')
    try:
        comm_rate = float(comm_raw) if (comm_raw is not None and str(comm_raw).strip() != '') else 0.0
        if comm_rate < 0.0:
            comm_rate = 0.0
    except ValueError:
        comm_rate = 0.0

    base_sal_raw = request.form.get('base_salary', '0').replace(',', '')
    base_salary = int(base_sal_raw) if base_sal_raw else 0
    can_manage_inv = bool(request.form.get('can_manage_inventory'))

    tenant_id = get_current_tenant_id()
    new_user = User(
        tenant_id=tenant_id,
        username=username,
        full_name=request.form.get('full_name', '').strip(),
        role=role,
        shop_id=int(request.form.get('shop_id', 1)),
        commission_rate=comm_rate,
        base_salary=base_salary,
        can_manage_inventory=can_manage_inv,
        phone=request.form.get('phone', '').strip(),
        card_number=request.form.get('card_number', '').strip()
    )
    new_user.set_password(request.form.get('password', '123456'))
    db.session.add(new_user)
    db.session.commit()
    log_activity(f"تعریف پرسنل جدید ({new_user.full_name}) با نقش {role}", session.get('full_name'), "پرسنل")
    flash(f'پرسنل جدید «{new_user.full_name}» با موفقیت ثبت شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@core_bp.route('/api/shift/summary_today', methods=['GET'])
def api_shift_summary_today():
    """استعلام مقادیر کارکرد سیستمی امروز برای فرم بستن دخل فروشنده"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً وارد سیستم شوید.'}), 401
        
    user = User.query.get(session['user_id'])
    shop_id = session.get('shop_id') or (user.shop_id if user else 1) or 1
    now_j = jdatetime.datetime.now()
    
    # فاکتورهای امروز شعبه
    today_invoices = Invoice.query.filter(
        Invoice.shop_id == shop_id,
        Invoice.shamsi_year == now_j.year,
        Invoice.shamsi_month == now_j.month,
        Invoice.shamsi_day == now_j.day,
        Invoice.status == 'final'
    ).all()
    
    sales = [inv for inv in today_invoices if inv.invoice_type == 'sale']
    returns = [inv for inv in today_invoices if inv.invoice_type == 'return']
    
    sys_pos = sum(inv.paid_pos or 0 for inv in sales) - sum(inv.paid_pos or 0 for inv in returns)
    sys_cash = sum(inv.paid_cash or 0 for inv in sales) - sum(inv.paid_cash or 0 for inv in returns)
    sys_card = sum(inv.paid_card or 0 for inv in sales) - sum(inv.paid_card or 0 for inv in returns)
    
    sys_cheques = 0
    sys_cheques_count = 0
    for inv in sales:
        for chk in inv.cheques:
            sys_cheques += chk.amount or 0
            sys_cheques_count += 1
            
    sys_total = sum(inv.total_amount or 0 for inv in sales) - sum(inv.total_amount or 0 for inv in returns)
    
    # خریدهای نقدی کسر شده از دخل امروز این شعبه
    today_purchases_cash = db.session.query(func.sum(PurchaseInvoice.total_amount)).filter(
        PurchaseInvoice.shop_id == shop_id,
        PurchaseInvoice.payment_source == 'shop_cash',
        PurchaseInvoice.shamsi_year == now_j.year,
        PurchaseInvoice.shamsi_month == now_j.month,
        PurchaseInvoice.shamsi_day == now_j.day
    ).scalar() or 0
    
    expected_cash = max(0, sys_cash - today_purchases_cash)

    return jsonify({
        'success': True,
        'date_shamsi': now_j.strftime("%Y/%m/%d"),
        'shop_id': shop_id,
        'system_pos': sys_pos,
        'system_cash': sys_cash,
        'today_purchases_cash': today_purchases_cash,
        'expected_cash_in_register': expected_cash,
        'system_card': sys_card,
        'system_cheques': sys_cheques,
        'system_cheques_count': sys_cheques_count,
        'invoices_count': len(today_invoices),
        'total_sales': sys_total
    })


@core_bp.route('/shift/submit_report', methods=['POST'])
def submit_shift_report():
    """ثبت نهایی گزارش پایان روز و بستن شیفت توسط فروشنده"""
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    user = User.query.get(session['user_id'])
    shop_id = session.get('shop_id') or (user.shop_id if user else 1) or 1
    now_j = jdatetime.datetime.now()
    
    # مبالغ اعلامی فروشنده
    reported_pos = safe_int(request.form.get('reported_pos_amount'), 0)
    reported_cash = safe_int(request.form.get('reported_cash_amount'), 0)
    reported_card = safe_int(request.form.get('reported_card_amount'), 0)
    reported_cheques = safe_int(request.form.get('reported_cheques_amount'), 0)
    reported_cheques_count = safe_int(request.form.get('reported_cheques_count'), 0)
    notes = request.form.get('notes', '').strip()
    
    # آپلود تصویر فیش پوز (عکس رول کارتخوان)
    pos_slip_data = None
    pos_file = request.files.get('pos_slip_image')
    if pos_file and pos_file.filename:
        try:
            b = pos_file.read()
            ext = pos_file.filename.rsplit('.', 1)[-1].lower() if '.' in pos_file.filename else 'jpg'
            pos_slip_data = f"data:image/{ext};base64," + base64.b64encode(b).decode('utf-8')
        except Exception as slip_err:
            app.logger.warning(f"POS slip upload error: {slip_err}")
            
    # محاسبه مقادیر سیستمی فاکتورهای امروز شعبه
    today_invoices = Invoice.query.filter(
        Invoice.shop_id == shop_id,
        Invoice.shamsi_year == now_j.year,
        Invoice.shamsi_month == now_j.month,
        Invoice.shamsi_day == now_j.day,
        Invoice.status == 'final'
    ).all()
    
    sales = [inv for inv in today_invoices if inv.invoice_type == 'sale']
    returns = [inv for inv in today_invoices if inv.invoice_type == 'return']
    
    sys_pos = sum(inv.paid_pos or 0 for inv in sales) - sum(inv.paid_pos or 0 for inv in returns)
    sys_cash = sum(inv.paid_cash or 0 for inv in sales) - sum(inv.paid_cash or 0 for inv in returns)
    sys_card = sum(inv.paid_card or 0 for inv in sales) - sum(inv.paid_card or 0 for inv in returns)
    
    sys_cheques = 0
    for inv in sales:
        for chk in inv.cheques:
            sys_cheques += chk.amount or 0
            
    sys_total = sum(inv.total_amount or 0 for inv in sales) - sum(inv.total_amount or 0 for inv in returns)
    
    # خریدهای انبار کسر شده از دخل امروز
    today_purchases_cash = db.session.query(func.sum(PurchaseInvoice.total_amount)).filter(
        PurchaseInvoice.shop_id == shop_id,
        PurchaseInvoice.payment_source == 'shop_cash',
        PurchaseInvoice.shamsi_year == now_j.year,
        PurchaseInvoice.shamsi_month == now_j.month,
        PurchaseInvoice.shamsi_day == now_j.day
    ).scalar() or 0
    
    # مغایرت‌گیری هوشمند
    pos_diff = reported_pos - sys_pos
    # نقد دخل اعلامی با نقد انتظاری (سیستم منهای خریدها)
    expected_cash = max(0, sys_cash - today_purchases_cash)
    cash_diff = reported_cash - expected_cash
    
    status = 'balanced' if (pos_diff == 0 and cash_diff == 0) else 'discrepancy'
    
    # بررسی آیا قبلاً برای امروز گزارشی ثبت شده؟ بروزرسانی یا ثبت رکورد جدید
    existing_report = DailyShiftReport.query.filter_by(
        user_id=user.id,
        shop_id=shop_id,
        shamsi_year=now_j.year,
        shamsi_month=now_j.month,
        shamsi_day=now_j.day
    ).first()
    
    if existing_report:
        report = existing_report
        report.reported_pos_amount = reported_pos
        report.reported_cash_amount = reported_cash
        report.reported_card_amount = reported_card
        report.reported_cheques_amount = reported_cheques
        report.reported_cheques_count = reported_cheques_count
        if pos_slip_data:
            report.pos_slip_image = pos_slip_data
        report.notes = notes
    else:
        report = DailyShiftReport(
            user_id=user.id,
            shop_id=shop_id,
            shamsi_year=now_j.year,
            shamsi_month=now_j.month,
            shamsi_day=now_j.day,
            shamsi_date_time=now_j.strftime("%Y/%m/%d - %H:%M:%S"),
            pos_slip_image=pos_slip_data,
            reported_pos_amount=reported_pos,
            reported_cash_amount=reported_cash,
            reported_card_amount=reported_card,
            reported_cheques_amount=reported_cheques,
            reported_cheques_count=reported_cheques_count,
            notes=notes
        )
        db.session.add(report)
        
    report.system_pos_amount = sys_pos
    report.system_cash_amount = sys_cash
    report.system_card_amount = sys_card
    report.system_cheques_amount = sys_cheques
    report.system_invoices_count = len(today_invoices)
    report.system_total_sales = sys_total
    report.cash_expenses_deducted = today_purchases_cash
    report.pos_difference = pos_diff
    report.cash_difference = cash_diff
    report.status = status
    
    db.session.commit()
    
    status_label = "بدون مغایرت و تراز کامل ✅" if status == 'balanced' else f"با مغایرت (پوز: {pos_diff:+,} | دخل نقد: {cash_diff:+,}) ⚠️"
    log_activity(f"ثبت گزارش پایان روز و بستن دخل توسط {user.full_name} ({status_label})", user.full_name, "فروش / دخل")
    flash(f'گزارش پایان روز شما با موفقیت ثبت شد ({status_label}). خسته نباشید!', 'success')
    return redirect(url_for('seller_dashboard'))


@core_bp.route('/admin/shift_reports', methods=['GET'])
def admin_shift_reports_view():
    """مشاهده لیست کلیه گزارش‌های پایان روز فروشندگان توسط مدیریت"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    tenant_shop_ids = [s.id for s in shops] or [1, 2]
    
    reports = DailyShiftReport.query.filter(DailyShiftReport.shop_id.in_(tenant_shop_ids)).order_by(DailyShiftReport.id.desc()).limit(120).all()
    
    return render_template(
        'shift_reports.html',
        reports=reports,
        shops=shops
    )


@core_bp.route('/admin/shift_report/verify/<int:report_id>', methods=['POST'])
def verify_shift_report(report_id):
    """تایید گزارش دخل توسط مدیریت"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'غیرمجاز'}), 403
    rep = DailyShiftReport.query.get_or_404(report_id)
    rep.is_verified_by_admin = True
    rep.admin_notes = request.form.get('admin_notes', 'تایید شد')
    db.session.commit()
    log_activity(f"تایید گزارش پایان روز شماره {rep.id} متعلق به {rep.user.full_name if rep.user else ''}", session.get('full_name'), "مالی")
    flash('گزارش فروشنده با موفقیت تایید گردید.', 'success')
    return redirect(request.referrer or url_for('admin_shift_reports_view'))


@core_bp.route('/admin/backup')
def download_backup():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    
    res = perform_system_backup(label="manual")
    if res.get('success') and os.path.exists(res.get('path')):
        log_activity("تهیه و دانلود نسخه پشتیبان دیتابیس (پشتیبان‌گیری اتمیک و زنده)", session.get('full_name'), "امنیت")
        return send_file(res['path'], as_attachment=True, download_name=res['filename'], mimetype='application/x-sqlite3')
    else:
        log_activity("دانلود فایل بکاپ مستقیم دیتابیس", session.get('full_name'), "امنیت")
        now_str = jdatetime.datetime.now().strftime("%Y%m%d_%H%M")
        return send_file(db_path, as_attachment=True, download_name=f"Backup_Tahmasebi_{now_str}.db")


@core_bp.route('/api/admin/backups/list')
def api_backups_list():
    """لیست نسخه‌های پشتیبان موجود در سیستم برای نمایش در پنل تنظیمات"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'عدم دسترسی'}), 403
    try:
        files = []
        if os.path.exists(BACKUPS_DIR):
            for fname in os.listdir(BACKUPS_DIR):
                if fname.endswith('.db'):
                    fpath = os.path.join(BACKUPS_DIR, fname)
                    mtime = os.path.getmtime(fpath)
                    dt = jdatetime.datetime.fromtimestamp(mtime)
                    files.append({
                        'filename': fname,
                        'size': os.path.getsize(fpath),
                        'size_mb': round(os.path.getsize(fpath) / (1024 * 1024), 2),
                        'shamsi_date': dt.strftime("%Y/%m/%d %H:%M:%S"),
                        'timestamp': mtime
                    })
        files.sort(key=lambda x: x['timestamp'], reverse=True)
        return jsonify({'success': True, 'backups': files, 'count': len(files)})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e), 'backups': []})


@core_bp.route('/api/admin/backups/create', methods=['POST'])
def api_backups_create():
    """تهیه فوری نسخه پشتیبان با کلیک ادمین"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'عدم دسترسی'}), 403
    res = perform_system_backup(label="instant")
    if res.get('success'):
        log_activity(f"تهیه فوری پشتیبان دیتابیس: {res['filename']}", session.get('full_name'), "امنیت")
        return jsonify({'success': True, 'message': 'نسخه پشتیبان با موفقیت و سلامت کامل ذخیره شد.', 'backup': res})
    else:
        return jsonify({'success': False, 'message': f"خطا در ایجاد پشتیبان: {res.get('error')}"})


@core_bp.route('/admin/backups/download/<filename>')
def download_specific_backup(filename):
    """دانلود یک نسخه پشتیبان خاص از لیست بکاپ‌ها"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    safe_name = os.path.basename(filename)
    target_path = os.path.join(BACKUPS_DIR, safe_name)
    if os.path.exists(target_path) and safe_name.endswith('.db'):
        log_activity(f"دانلود نسخه پشتیبان {safe_name}", session.get('full_name'), "امنیت")
        return send_file(target_path, as_attachment=True, download_name=safe_name, mimetype='application/x-sqlite3')
    flash('فایل پشتیبان مورد نظر یافت نشد.', 'danger')
    return redirect(url_for('store_settings_view'))


@core_bp.route('/api/admin/backups/test_email', methods=['POST'])
def api_test_backup_email():
    """ارسال فوری ایمیل آزمایشی پشتیبان دیتابیس به جیمیل مدیریت جهت تست اتصال"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'عدم دسترسی'}), 403

    target_email = request.form.get('email') or (request.json.get('email') if request.is_json else None)
    res = send_backup_email(recipient=target_email, custom_subject="🧪 تست موفقیت‌آمیز ارسال نسخه پشتیبان دیتابیس طهماسبی به جیمیل")
    if res.get('success'):
        log_activity(f"ارسال ایمیل آزمایشی بکاپ به {target_email or 'جیمیل مدیریت'}", session.get('full_name'), "امنیت")
    return jsonify(res)


@core_bp.route('/api/admin/financial_summary')
def api_admin_financial_summary():
    """ای‌پی‌آی زنده دریافت شاخص‌های مالی و سود و زیان فروشگاه برای داشبورد و ابزارها"""
    if not has_vanity_production_access():
        return jsonify({'error': 'Unauthorized'}), 403
    now_j = jdatetime.datetime.now()
    month = request.args.get('month', default=now_j.month, type=int)
    year = request.args.get('year', default=now_j.year, type=int)
    summary = calculate_store_financial_summary(year, month)
    return jsonify({
        'status': 'success',
        'year': year,
        'month': month,
        'month_name': PERSIAN_MONTHS.get(month, ''),
        'summary': summary
    })


