# -*- coding: utf-8 -*-
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response
from blueprints.common import *

workshop_bp = Blueprint('workshop', __name__)

@workshop_bp.route('/admin/vanity-production')
def admin_vanity_production():
    """
    سامانه هوشمند ثبت آمار روزانه و رهگیری ۷ مرحله خط تولید کابین روشویی
    """
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    if not has_vanity_production_access():
        flash('دسترسی غیرمجاز: این بخش ویژه پنل مدیریت سیستم است.', 'danger')
        target = 'admin_dashboard' if session.get('role') == 'admin' else 'seller_dashboard'
        return redirect(url_for(target))
        
    return render_template('vanity_production.html')


@workshop_bp.route('/api/workshop/data', methods=['GET'])
def api_workshop_data():
    """دریافت مدل‌ها و رکوردهای آمار روزانه کارگاه از دیتابیس پایدار سرور"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    try:
        models = VanityCabinetModel.query.order_by(VanityCabinetModel.created_at.asc()).all()
        if not models:
            seed_defaults = [
                {'id': 'model-1', 'code': 'VN-60', 'name': 'کابین روشویی وال‌هنگ مدل ونیز ۶۰', 'dimensions': '60x42x50', 'category': 'وال‌هنگ (دیواری)', 'color_finish': 'سفید براق'},
                {'id': 'model-2', 'code': 'RY-80', 'name': 'کابین روشویی کلاسیک مدل رویال ۸۰', 'dimensions': '80x48x85', 'category': 'پایه‌دار کلاسیک', 'color_finish': 'طوسی مات'},
                {'id': 'model-3', 'code': 'PR-100', 'name': 'کابین روشویی مدرن فلت مدل پارما ۱۰۰', 'dimensions': '100x46x45', 'category': 'مدرن فلت', 'color_finish': 'مشکی سوپرمات'},
                {'id': 'model-4', 'code': 'ML-75', 'name': 'ست کابین و آینه‌باکس مدل میلان ۷۵', 'dimensions': '75x44x82', 'category': 'ست آینه‌باکس و کابین', 'color_finish': 'طرح چوب گردو'},
            ]
            for s in seed_defaults:
                m = VanityCabinetModel(
                    id=s['id'],
                    code=s['code'],
                    name=s['name'],
                    dimensions=s['dimensions'],
                    category=s['category'],
                    color_finish=s['color_finish'],
                    initial_cutting=0,
                    initial_frame_assembly=0,
                    initial_pre_putty_sanding=0,
                    initial_putty=0,
                    initial_post_putty_sanding=0,
                    initial_painted=0,
                    initial_final_packaged=0
                )
                db.session.add(m)
            db.session.commit()
            models = VanityCabinetModel.query.order_by(VanityCabinetModel.created_at.asc()).all()

        # اطمینان از وجود کلیه جداول خط تولید کارگاه در پایگاه داده
        try:
            VanityCabinetModel.__table__.create(db.engine, checkfirst=True)
            VanityProductionLog.__table__.create(db.engine, checkfirst=True)
            VanityWorkshopStage.__table__.create(db.engine, checkfirst=True)
        except Exception:
            pass

        stages = VanityWorkshopStage.query.order_by(VanityWorkshopStage.order.asc()).all()
        if not stages:
            default_stages = [
                {'id': 'cutting', 'order': 1, 'title': 'برش', 'short_title': '۱. برش', 'workstation_role': 'ایستگاه برش ورق PVC و MDF', 'next_stage_label': 'آماده مونتاژ (کلاف)', 'description': 'برش دقیق قطعات بدنه، درب‌ها و قیدهای کابین روشویی طبق نقشه', 'default_target_daily': 30},
                {'id': 'frame_assembly', 'order': 2, 'title': 'مونتاژ (کلاف)', 'short_title': '۲. مونتاژ (کلاف)', 'workstation_role': 'ایستگاه کلاف‌کوبی و مونتاژ خام', 'next_stage_label': 'آماده سمباده پیش بتونه', 'description': 'مونتاژ بدنه خام، کلاف‌بندی، چسب‌کاری و میخ‌کوبی اسکلت کابین', 'default_target_daily': 26},
                {'id': 'pre_putty_sanding', 'order': 3, 'title': 'سمباده پیش بتونه', 'short_title': '۳. سمباده پیش بتونه', 'workstation_role': 'ایستگاه سمباده‌زنی خام', 'next_stage_label': 'آماده بتونه', 'description': 'گیریس‌گیری، هم‌سطح‌سازی لبه‌های برش و سمباده اولیه پیش از بتونه‌کاری', 'default_target_daily': 25},
                {'id': 'putty', 'order': 4, 'title': 'بتونه', 'short_title': '۴. بتونه', 'workstation_role': 'ایستگاه بتونه‌کاری و درزگیری', 'next_stage_label': 'آماده سمباده بعد از بتونه', 'description': 'بتونه‌کاری درزها، جای میخ‌ها و منافذ سطح کابین و درب‌ها', 'default_target_daily': 25},
                {'id': 'post_putty_sanding', 'order': 5, 'title': 'سمباده بعد از بتونه', 'short_title': '۵. سمباده بعد از بتونه', 'workstation_role': 'ایستگاه پرداخت و زیرسازی رنگ', 'next_stage_label': 'آماده رنگ‌آمیزی', 'description': 'سمباده‌زنی ظریف پس از خشک شدن بتونه برای ایجاد سطح کاملاً صیقلی', 'default_target_daily': 24},
                {'id': 'painted', 'order': 6, 'title': 'رنگ شده', 'short_title': '۶. رنگ شده', 'workstation_role': 'کابین رنگ (آستر و رنگ نهایی)', 'next_stage_label': 'آماده مونتاژ و بسته‌بندی', 'description': 'پاشش آستر پلی‌اورتان و رنگ نهایی ضدآب و خشک شدن کامل در کوره/اتاق رنگ', 'default_target_daily': 22},
                {'id': 'final_packaged', 'order': 7, 'title': 'مونتاژ شده و بسته بندی شده', 'short_title': '۷. مونتاژ و بسته‌بندی', 'workstation_role': 'ایستگاه یراق‌کوبی و بسته‌بندی نهایی', 'next_stage_label': 'تکمیل شده در انبار ارسال', 'description': 'نصب لولا آرام‌بند، جک، دستگیره، کاسه روشویی، کنترل کیفیت و کارتن‌پیچی', 'default_target_daily': 20},
            ]
            for ds in default_stages:
                st = VanityWorkshopStage(
                    id=ds['id'],
                    order=ds['order'],
                    title=ds['title'],
                    short_title=ds['short_title'],
                    workstation_role=ds['workstation_role'],
                    next_stage_label=ds['next_stage_label'],
                    description=ds['description'],
                    default_target_daily=ds['default_target_daily']
                )
                db.session.add(st)
            db.session.commit()
            stages = VanityWorkshopStage.query.order_by(VanityWorkshopStage.order.asc()).all()

        logs = VanityProductionLog.query.order_by(VanityProductionLog.created_at.desc()).all()

        return jsonify({
            'success': True,
            'models': [m.to_dict() for m in models],
            'stages': [s.to_dict() for s in stages],
            'logs': [l.to_dict() for l in logs]
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop/models', methods=['POST'])
def api_workshop_save_model():
    """افزودن یا به‌روزرسانی مدل کابین در دیتابیس دائم"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'success': False, 'message': 'نام مدل الزامی است'}), 400

    model_id = data.get('id') or f"model-{int(datetime.utcnow().timestamp()*1000)}"
    model = VanityCabinetModel.query.get(model_id)
    if not model:
        model = VanityCabinetModel.query.filter(VanityCabinetModel.name == name).first()
        if not model:
            model = VanityCabinetModel(id=model_id, name=name)
            db.session.add(model)

    model.name = name
    model.code = data.get('code') or model.code or name
    model.dimensions = data.get('dimensions') or model.dimensions or 'سفارشی'
    model.category = data.get('category') or model.category or 'وال‌هنگ (دیواری)'
    model.color_finish = data.get('colorFinish') or model.color_finish or 'پلی‌اورتان'

    init_wip = data.get('initialStageWip') or {}
    if 'cutting' in init_wip: model.initial_cutting = int(init_wip.get('cutting') or 0)
    if 'frame_assembly' in init_wip: model.initial_frame_assembly = int(init_wip.get('frame_assembly') or 0)
    if 'pre_putty_sanding' in init_wip: model.initial_pre_putty_sanding = int(init_wip.get('pre_putty_sanding') or 0)
    if 'putty' in init_wip: model.initial_putty = int(init_wip.get('putty') or 0)
    if 'post_putty_sanding' in init_wip: model.initial_post_putty_sanding = int(init_wip.get('post_putty_sanding') or 0)
    if 'painted' in init_wip: model.initial_painted = int(init_wip.get('painted') or 0)
    if 'final_packaged' in init_wip: model.initial_final_packaged = int(init_wip.get('final_packaged') or 0)

    try:
        db.session.commit()
        return jsonify({'success': True, 'model': model.to_dict()})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop/models/<model_id>', methods=['DELETE'])
def api_workshop_delete_model(model_id):
    """حذف مدل از دیتابیس دائم"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    model = VanityCabinetModel.query.get(model_id)
    if not model:
        return jsonify({'success': False, 'message': 'مدل پیدا نشد'}), 404

    try:
        db.session.delete(model)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop/stages', methods=['POST'])
def api_workshop_save_stage():
    """افزودن یا به‌روزرسانی ایستگاه کاری جدید خط تولید در دیتابیس دائم"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    data = request.get_json(silent=True) or {}
    title = (data.get('title') or '').strip()
    if not title:
        return jsonify({'success': False, 'message': 'عنوان ایستگاه کاری الزامی است'}), 400

    stage_id = (data.get('id') or '').strip()
    if not stage_id:
        stage_id = f"stage_{int(datetime.utcnow().timestamp()*1000)}"

    stage = VanityWorkshopStage.query.get(stage_id)
    if not stage:
        max_order = db.session.query(func.max(VanityWorkshopStage.order)).scalar() or 0
        order = int(data.get('order') or (max_order + 1))
        stage = VanityWorkshopStage(id=stage_id, title=title, order=order)
        db.session.add(stage)

    stage.title = title
    if 'order' in data and data['order']:
        stage.order = int(data['order'])
    stage.short_title = data.get('shortTitle') or f"{stage.order}. {title}"
    stage.workstation_role = data.get('workstationRole') or f"ایستگاه {title}"
    stage.next_stage_label = data.get('nextStageLabel') or 'مرحله بعد'
    stage.description = data.get('description') or ''
    stage.default_target_daily = int(data.get('defaultTargetDaily') or 20)

    try:
        db.session.commit()
        return jsonify({'success': True, 'stage': stage.to_dict()})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop/stages/<stage_id>', methods=['DELETE'])
def api_workshop_delete_stage(stage_id):
    """حذف ایستگاه کاری سفارشی از دیتابیس دائم"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    stage = VanityWorkshopStage.query.get(stage_id)
    if not stage:
        return jsonify({'success': False, 'message': 'ایستگاه پیدا نشد'}), 404

    try:
        db.session.delete(stage)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop/logs', methods=['POST'])
def api_workshop_save_logs():
    """ثبت آمار کارکرد (تکی یا گروهی) در دیتابیس دائم با مقاومت در برابر قفل دیتابیس و تلاش مجدد"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز. لطفاً وارد پنل مدیریت شوید.'}), 403

    data = request.get_json(silent=True) or {}
    items = data.get('logs') if isinstance(data, dict) and 'logs' in data else data
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        items = []

    if not items:
        return jsonify({'success': True, 'count': 0, 'message': 'رکوردی برای ثبت دریافت نشد.'})

    # اطمینان از آماده بودن جداول پایگاه داده
    try:
        VanityCabinetModel.__table__.create(db.engine, checkfirst=True)
        VanityProductionLog.__table__.create(db.engine, checkfirst=True)
    except Exception:
        pass

    import time
    max_retries = 3
    for attempt in range(max_retries):
        try:
            saved_count = 0
            for idx, item in enumerate(items):
                log_id = (item.get('id') or '').strip()
                if not log_id:
                    log_id = f"log-{int(datetime.utcnow().timestamp()*1000)}-{idx}"
                model_id = (item.get('modelId') or '').strip()
                stage_id = (item.get('stageId') or '').strip()
                date_str = (item.get('date') or '').strip() or datetime.utcnow().strftime('%Y-%m-%d')
                quantity = int(item.get('quantity') or 0)
                defect_count = int(item.get('defectCount') or 0)
                operator_name = (item.get('operatorName') or '').strip()
                note = (item.get('note') or '').strip()

                if not model_id or not stage_id or quantity <= 0:
                    continue

                model = VanityCabinetModel.query.get(model_id)
                if not model:
                    model = VanityCabinetModel(id=model_id, name=f"مدل {model_id}")
                    db.session.add(model)
                    db.session.flush()

                existing = VanityProductionLog.query.get(log_id)
                if existing:
                    existing.quantity = quantity
                    existing.defect_count = defect_count
                    existing.operator_name = operator_name
                    existing.note = note
                    existing.date = date_str
                    existing.stage_id = stage_id
                    existing.model_id = model_id
                else:
                    log_entry = VanityProductionLog(
                        id=log_id,
                        date=date_str,
                        model_id=model_id,
                        stage_id=stage_id,
                        quantity=quantity,
                        defect_count=defect_count,
                        operator_name=operator_name,
                        note=note
                    )
                    db.session.add(log_entry)
                saved_count += 1

            db.session.commit()
            return jsonify({'success': True, 'count': saved_count})
        except Exception as e:
            db.session.rollback()
            if attempt < max_retries - 1:
                time.sleep(0.2)
                continue
            app.logger.error(f"Error saving vanity production logs: {e}", exc_info=True)
            return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop/logs/<log_id>', methods=['DELETE'])
def api_workshop_delete_log(log_id):
    """حذف یک رکورد آمار از دیتابیس دائم"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    log_entry = VanityProductionLog.query.get(log_id)
    if not log_entry:
        return jsonify({'success': True})

    try:
        db.session.delete(log_entry)
        db.session.commit()
        return jsonify({'success': True})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop/reset', methods=['POST'])
def api_workshop_reset():
    """صفر کردن کامل کلیه آمار و رکوردهای کارگاه با حفظ مدل‌ها در دیتابیس دائم"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    data = request.get_json(silent=True) or {}
    if not data.get('confirmed'):
        return jsonify({'success': False, 'message': 'تاییدیه ارسال نشده است'}), 400

    try:
        VanityProductionLog.query.delete()
        for m in VanityCabinetModel.query.all():
            m.initial_cutting = 0
            m.initial_frame_assembly = 0
            m.initial_pre_putty_sanding = 0
            m.initial_putty = 0
            m.initial_post_putty_sanding = 0
            m.initial_painted = 0
            m.initial_final_packaged = 0
        db.session.commit()
        return jsonify({'success': True, 'message': 'کلیه آمار کارگاه با موفقیت در دیتابیس صفر شد.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/workshop_orders')
def workshop_orders_hub():
    """
    میز کار و داشبورد مرکزی سفارشات ساخت کارگاه طهماسبی
    امکان ثبت سفارش جدید برای فروشندگان، پیگیری وضعیت، و ارجاع و مدیریت برای ادمین
    """
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    user_id = session.get('user_id')
    user_role = session.get('role', 'seller')
    user = db.session.get(User, user_id)
    if not user:
        return redirect(url_for('login'))

    is_user_admin = (user_role == 'admin' or user.role == 'admin')
    
    # فیلترها
    status_filter = request.args.get('status', '').strip()
    priority_filter = request.args.get('priority', '').strip()
    search_query = request.args.get('q', '').strip()
    seller_filter = request.args.get('seller_id', type=int)
    overdue_only = request.args.get('overdue') == '1'
    view_mode = request.args.get('view', 'kanban' if is_user_admin else 'table') # kanban / table
    
    query = CustomWorkshopOrder.query
    
    # اگر کاربر فروشنده است، سفارشات شعبه یا خودش را ببیند (مگر اینکه ادمین باشد)
    if not is_user_admin:
        if user.shop_id:
            query = query.filter((CustomWorkshopOrder.seller_id == user.id) | (CustomWorkshopOrder.shop_id == user.shop_id))
        else:
            query = query.filter(CustomWorkshopOrder.seller_id == user.id)
    elif seller_filter:
        query = query.filter(CustomWorkshopOrder.seller_id == seller_filter)
        
    if status_filter:
        query = query.filter(CustomWorkshopOrder.status == status_filter)
        
    if priority_filter:
        query = query.filter(CustomWorkshopOrder.priority == priority_filter)
        
    if search_query:
        norm_q = normalize_persian_text(search_query)
        query = query.filter(
            (CustomWorkshopOrder.customer_name.ilike(f'%{norm_q}%')) |
            (CustomWorkshopOrder.customer_phone.ilike(f'%{search_query}%')) |
            (CustomWorkshopOrder.order_number.ilike(f'%{search_query}%')) |
            (CustomWorkshopOrder.model_name.ilike(f'%{norm_q}%')) |
            (CustomWorkshopOrder.product_type.ilike(f'%{norm_q}%'))
        )
        
    all_orders = query.order_by(CustomWorkshopOrder.created_at.desc()).all()
    
    kanban_boards = {
        'pending': [],
        'approved': [],
        'in_production': [],
        'ready': [],
        'delivered': [],
        'cancelled': []
    }
    
    now_j = jdatetime.datetime.now()
    today_shamsi = now_j.strftime('%Y/%m/%d')
    
    overdue_orders = []
    for ord_item in all_orders:
        st_key = ord_item.status if ord_item.status in kanban_boards else 'pending'
        kanban_boards[st_key].append(ord_item)
        if ord_item.status not in ['delivered', 'cancelled'] and ord_item.promised_delivery_date:
            clean_prom = ord_item.promised_delivery_date.strip().replace('-', '/')
            if clean_prom < today_shamsi:
                overdue_orders.append(ord_item)
                
    if overdue_only:
        orders_list = overdue_orders
    else:
        orders_list = all_orders
        
    stats = {
        'total': len(all_orders),
        'pending': len(kanban_boards['pending']),
        'approved': len(kanban_boards['approved']),
        'in_production': len(kanban_boards['in_production']),
        'ready': len(kanban_boards['ready']),
        'delivered': len(kanban_boards['delivered']),
        'overdue': len(overdue_orders)
    }
    
    all_sellers = User.query.filter_by(role='seller', is_active=True).all() if is_user_admin else []
    all_shops = Shop.query.all()
    all_customers = Customer.query.order_by(Customer.name).limit(100).all()
    
    return render_template(
        'workshop_orders.html',
        orders=orders_list,
        kanban=kanban_boards,
        stats=stats,
        today_shamsi=today_shamsi,
        sellers=all_sellers,
        shops=all_shops,
        customers=all_customers,
        is_admin=is_user_admin,
        status_filter=status_filter,
        priority_filter=priority_filter,
        search_query=search_query,
        seller_filter=seller_filter,
        overdue_only=overdue_only,
        view_mode=view_mode
    )


@workshop_bp.route('/api/workshop_orders/create', methods=['POST'])
def api_create_workshop_order():
    """ثبت سفارش جدید کارگاهی توسط فروشنده یا مدیریت"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً ابتدا وارد سیستم شوید.'}), 401
        
    user_id = session.get('user_id')
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({'success': False, 'message': 'کاربر نامعتبر است.'}), 401
        
    data = request.form if request.form else (request.json or {})
    
    customer_name = (data.get('customer_name') or '').strip()
    if not customer_name:
        return jsonify({'success': False, 'message': 'نام مشتری الزامی است.'}), 400
        
    customer_phone = to_english_digits(data.get('customer_phone') or '').strip() or None
    if customer_phone:
        import re
        customer_phone = re.sub(r'[^\d]', '', customer_phone).strip() or None
    # استخراج اقلام سفارش (پشتیبانی از تک محصولی یا چند قلمی با یک مشتری)
    # اگر فرم به صورت چند قلمی ارسال شده باشد (آرایه‌های item_product_type[])
    item_product_types = request.form.getlist('item_product_type[]') if hasattr(request.form, 'getlist') else []
    
    items_to_create = []
    if item_product_types and len(item_product_types) > 0:
        item_model_names = request.form.getlist('item_model_name[]')
        item_quantities = request.form.getlist('item_quantity[]')
        item_sink_types = request.form.getlist('item_sink_type[]')
        item_widths = request.form.getlist('item_width[]')
        item_depths = request.form.getlist('item_depth[]')
        item_heights = request.form.getlist('item_height[]')
        item_dim_texts = request.form.getlist('item_dimensions_text[]')
        item_body_colors = request.form.getlist('item_body_color[]')
        item_door_colors = request.form.getlist('item_door_color[]')
        item_sheets = request.form.getlist('item_sheet_thickness[]')
        item_hinges = request.form.getlist('item_hinge_type[]')
        item_configs = request.form.getlist('item_door_drawer_config[]')
        item_mirrors = request.form.getlist('item_mirror_details[]')
        item_boxes = request.form.getlist('item_box_details[]')
        
        for i, p_type in enumerate(item_product_types):
            p_type_val = (p_type or 'کابین روشویی').strip()
            m_name_val = (item_model_names[i] if i < len(item_model_names) else '').strip()
            qty_val = safe_int(to_english_digits(item_quantities[i] if i < len(item_quantities) else 1))
            if qty_val < 1: qty_val = 1
            s_type_val = (item_sink_types[i] if i < len(item_sink_types) else '').strip()
            w_val = safe_int(to_english_digits(item_widths[i] if i < len(item_widths) else 0))
            d_val = safe_int(to_english_digits(item_depths[i] if i < len(item_depths) else 0))
            h_val = safe_int(to_english_digits(item_heights[i] if i < len(item_heights) else 0))
            dim_text_val = (item_dim_texts[i] if i < len(item_dim_texts) else '').strip()
            if not dim_text_val and (w_val or d_val or h_val):
                dims = []
                if w_val: dims.append(f"عرض {w_val}")
                if d_val: dims.append(f"عمق {d_val}")
                if h_val: dims.append(f"ارتفاع {h_val}")
                dim_text_val = " × ".join(dims)
            b_col_val = (item_body_colors[i] if i < len(item_body_colors) else '').strip()
            d_col_val = (item_door_colors[i] if i < len(item_door_colors) else '').strip()
            sheet_val = (item_sheets[i] if i < len(item_sheets) else 'ورق ۱۶ میل PVC ضدآب').strip()
            hinge_val = (item_hinges[i] if i < len(item_hinges) else 'لولای تمام استیل آرام‌بند').strip()
            conf_val = (item_configs[i] if i < len(item_configs) else '').strip()
            mir_val = (item_mirrors[i] if i < len(item_mirrors) else '').strip()
            box_val = (item_boxes[i] if i < len(item_boxes) else '').strip()
            
            items_to_create.append({
                'product_type': p_type_val,
                'model_name': m_name_val,
                'quantity': qty_val,
                'sink_type': s_type_val,
                'width': w_val,
                'depth': d_val,
                'height': h_val,
                'dimensions_text': dim_text_val,
                'body_color': b_col_val,
                'door_color': d_col_val,
                'sheet_thickness': sheet_val,
                'hinge_type': hinge_val,
                'door_drawer_config': conf_val,
                'mirror_details': mir_val,
                'box_details': box_val
            })
    
    if not items_to_create:
        # تک محصولی کلاسیک
        product_type = (data.get('product_type') or 'کابین روشویی').strip()
        model_name = (data.get('model_name') or '').strip()
        quantity = safe_int(to_english_digits(data.get('quantity') or 1))
        if quantity < 1:
            quantity = 1
        
        width = safe_int(to_english_digits(data.get('width') or 0))
        depth = safe_int(to_english_digits(data.get('depth') or 0))
        height = safe_int(to_english_digits(data.get('height') or 0))
        dimensions_text = (data.get('dimensions_text') or '').strip()
        if not dimensions_text and (width or depth or height):
            dims = []
            if width: dims.append(f"عرض {width}")
            if depth: dims.append(f"عمق {depth}")
            if height: dims.append(f"ارتفاع {height}")
            dimensions_text = " × ".join(dims)
            
        body_color = (data.get('body_color') or '').strip()
        door_color = (data.get('door_color') or '').strip()
        sheet_thickness = (data.get('sheet_thickness') or 'ورق ۱۶ میل PVC ضدآب').strip()
        hinge_type = (data.get('hinge_type') or 'لولای تمام استیل آرام‌بند').strip()
        door_drawer_config = (data.get('door_drawer_config') or '').strip()
        mirror_details = (data.get('mirror_details') or '').strip()
        box_details = (data.get('box_details') or '').strip()
        sink_type = (data.get('sink_type') or '').strip()
        
        items_to_create.append({
            'product_type': product_type,
            'model_name': model_name,
            'quantity': quantity,
            'sink_type': sink_type,
            'width': width,
            'depth': depth,
            'height': height,
            'dimensions_text': dimensions_text,
            'body_color': body_color,
            'door_color': door_color,
            'sheet_thickness': sheet_thickness,
            'hinge_type': hinge_type,
            'door_drawer_config': door_drawer_config,
            'mirror_details': mirror_details,
            'box_details': box_details
        })
    
    priority = (data.get('priority') or 'normal').strip()
    promised_delivery_date = to_english_digits(data.get('promised_delivery_date') or '').strip()
    special_notes = (data.get('special_notes') or '').strip()
    assigned_worker = (data.get('assigned_worker') or 'رضا ویسی').strip()
    
    estimated_cost = safe_int(to_english_digits(data.get('estimated_cost') or 0))
    customer_price = safe_int(to_english_digits(data.get('customer_price') or 0))
    prepaid_amount = safe_int(to_english_digits(data.get('prepaid_amount') or 0))
    
    shop_id = user.shop_id or (Shop.query.first().id if Shop.query.first() else 1)
    if is_admin() and data.get('shop_id'):
        shop_id = safe_int(data.get('shop_id')) or shop_id
        
    seller_id = user.id
    if is_admin() and data.get('seller_id'):
        seller_id = safe_int(data.get('seller_id')) or user.id
        
    now_j = jdatetime.datetime.now()
    shamsi_date = now_j.strftime('%Y/%m/%d %H:%M')
    shamsi_year = now_j.year
    shamsi_month = now_j.month
    
    images = [None, None, None]
    
    # پردازش تصاویر آپلودی
    for idx, key in enumerate(['image_1_file', 'image_2_file', 'image_3_file']):
        file = request.files.get(key)
        if file and file.filename:
            try:
                import io
                from PIL import Image
                img = Image.open(file.stream)
                if img.mode in ('RGBA', 'P'):
                    img = img.convert('RGB')
                max_dim = 1400
                if max(img.width, img.height) > max_dim:
                    img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format='JPEG', quality=80, optimize=True)
                b64 = base64.b64encode(buf.getvalue()).decode('utf-8')
                images[idx] = f"data:image/jpeg;base64,{b64}"
            except Exception as e:
                app.logger.warning(f"Error processing order image {key}: {e}")
                
    for idx, key in enumerate(['image_1', 'image_2', 'image_3']):
        if not images[idx] and data.get(key):
            val = data.get(key).strip()
            if val.startswith('data:image'):
                images[idx] = val
                
    customer_id = None
    try:
        customer = get_or_create_customer(customer_name, customer_phone)
        customer_id = customer.id if customer else None
    except Exception as e:
        app.logger.warning(f"Error get_or_create_customer in workshop order: {e}")
    
    today_count = CustomWorkshopOrder.query.filter_by(shamsi_year=shamsi_year).count() + 1
    created_orders = []
    
    try:
        for idx, item in enumerate(items_to_create):
            order_number = f"ORD-{shamsi_year}-{today_count:04d}"
            while CustomWorkshopOrder.query.filter_by(order_number=order_number).first():
                today_count += 1
                order_number = f"ORD-{shamsi_year}-{today_count:04d}"
            today_count += 1
            
            # تقسیم یا تخصیص بیعانه و مبالغ برای آیتم اول
            item_prepaid = prepaid_amount if idx == 0 else 0
            item_customer_price = customer_price if len(items_to_create) == 1 else 0
            item_estimated_cost = estimated_cost if len(items_to_create) == 1 else 0
            
            new_order = CustomWorkshopOrder(
                order_number=order_number,
                seller_id=seller_id,
                shop_id=shop_id,
                customer_id=customer_id,
                customer_name=customer_name,
                customer_phone=customer_phone,
                product_type=item['product_type'],
                model_name=item['model_name'],
                quantity=item['quantity'],
                width=item['width'],
                depth=item['depth'],
                height=item['height'],
                dimensions_text=item['dimensions_text'],
                body_color=item['body_color'],
                door_color=item['door_color'],
                sheet_thickness=item['sheet_thickness'],
                hinge_type=item['hinge_type'],
                door_drawer_config=item['door_drawer_config'],
                mirror_details=item['mirror_details'],
                box_details=item['box_details'],
                sink_type=item['sink_type'],
                status='pending',
                priority=priority,
                promised_delivery_date=promised_delivery_date,
                shamsi_date=shamsi_date,
                shamsi_year=shamsi_year,
                shamsi_month=shamsi_month,
                image_1=images[0],
                image_2=images[1],
                image_3=images[2],
                special_notes=special_notes,
                assigned_worker=assigned_worker,
                estimated_cost=item_estimated_cost,
                customer_price=item_customer_price,
                prepaid_amount=item_prepaid
            )
            db.session.add(new_order)
            created_orders.append(new_order)
            
        db.session.commit()
        
        ord_numbers = [o.order_number for o in created_orders]
        log_activity(f"ثبت {len(created_orders)} سفارش کارگاهی جدید ({', '.join(ord_numbers)}) برای {customer_name}", user.full_name, "کارگاه")
        
        first_order = created_orders[0]
        return jsonify({
            'success': True,
            'message': f'{len(created_orders)} قلم سفارش کارگاهی ({", ".join(ord_numbers)}) با موفقیت ثبت شد! 🔨',
            'order_id': first_order.id,
            'order_number': first_order.order_number,
            'order_numbers': ord_numbers,
            'created_count': len(created_orders),
            'order': first_order.to_dict()
        }), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'خطا در ثبت سفارش: {str(e)}'}), 500


@workshop_bp.route('/api/workshop_orders/<int:order_id>/update_status', methods=['POST'])
def api_update_workshop_order_status(order_id):
    """به‌روزرسانی وضعیت مرحله ساخت یا تحویل سفارش کارگاه"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 401
        
    user = db.session.get(User, session['user_id'])
    order = db.session.get(CustomWorkshopOrder, order_id)
    if not order:
        return jsonify({'success': False, 'message': 'سفارش یافت نشد'}), 404
    
    data = request.json or request.form or {}
    new_status = data.get('status')
    if not new_status or new_status not in ['pending', 'approved', 'in_production', 'ready', 'delivered', 'cancelled']:
        return jsonify({'success': False, 'message': 'وضعیت نامعتبر است'}), 400
        
    old_status = order.status
    order.status = new_status
    
    if new_status == 'delivered':
        now_j = jdatetime.datetime.now()
        order.delivered_at = now_j.strftime('%Y/%m/%d %H:%M')
        
    if data.get('assigned_worker'):
        order.assigned_worker = data.get('assigned_worker').strip()
        
    if data.get('admin_notes'):
        order.admin_notes = data.get('admin_notes').strip()
        
    try:
        db.session.commit()
        STATUS_FA = {
            'pending': 'در انتظار تایید',
            'approved': 'تایید و ارجاع به کارگاه',
            'in_production': 'در حال ساخت در کارگاه',
            'ready': 'آماده تحویل',
            'delivered': 'تحویل به مشتری',
            'cancelled': 'لغو شده'
        }
        log_activity(f"تغییر وضعیت سفارش کارگاهی {order.order_number} از «{STATUS_FA.get(old_status)}» به «{STATUS_FA.get(new_status)}»", user.full_name, "کارگاه")
        return jsonify({
            'success': True,
            'message': f'وضعیت سفارش به «{STATUS_FA.get(new_status)}» تغییر یافت.',
            'status': new_status,
            'status_fa': STATUS_FA.get(new_status)
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/api/workshop_orders/<int:order_id>', methods=['GET'])
def api_get_workshop_order(order_id):
    """دریافت جزئیات کامل سفارش کارگاهی جهت پر کردن فرم ویرایش"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 401
        
    order = db.session.get(CustomWorkshopOrder, order_id)
    if not order:
        return jsonify({'success': False, 'message': 'سفارش یافت نشد'}), 404
        
    return jsonify({
        'success': True,
        'order': order.to_dict()
    })


@workshop_bp.route('/api/workshop_orders/<int:order_id>/update', methods=['POST'])
def api_update_workshop_order(order_id):
    """ویرایش کامل مشخصات فنی، متریال، ابعاد، مشتری و تصاویر سفارش کارگاه"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً ابتدا وارد سیستم شوید.'}), 401
        
    user = db.session.get(User, session['user_id'])
    order = db.session.get(CustomWorkshopOrder, order_id)
    if not order:
        return jsonify({'success': False, 'message': 'سفارش یافت نشد'}), 404
        
    data = request.form if request.form else (request.json or {})
    
    # به‌روزرسانی مشتری
    customer_name = (data.get('customer_name') or '').strip()
    if customer_name:
        order.customer_name = customer_name
        
    customer_phone = to_english_digits(data.get('customer_phone') or '').strip() or None
    if customer_phone:
        import re
        customer_phone = re.sub(r'[^\d]', '', customer_phone).strip() or None
    order.customer_phone = customer_phone
    
    if is_admin() and data.get('shop_id'):
        order.shop_id = safe_int(data.get('shop_id')) or order.shop_id
        
    # به‌روزرسانی مشخصات کالا
    if data.get('product_type'):
        order.product_type = data.get('product_type').strip()
    if 'model_name' in data:
        order.model_name = (data.get('model_name') or '').strip()
    if data.get('quantity'):
        qty = safe_int(to_english_digits(data.get('quantity')))
        if qty >= 1:
            order.quantity = qty
            
    # ابعاد
    if 'width' in data:
        order.width = safe_int(to_english_digits(data.get('width') or 0))
    if 'depth' in data:
        order.depth = safe_int(to_english_digits(data.get('depth') or 0))
    if 'height' in data:
        order.height = safe_int(to_english_digits(data.get('height') or 0))
    if 'dimensions_text' in data:
        dim_text = (data.get('dimensions_text') or '').strip()
        if not dim_text and (order.width or order.depth or order.height):
            dims = []
            if order.width: dims.append(f"عرض {order.width}")
            if order.depth: dims.append(f"عمق {order.depth}")
            if order.height: dims.append(f"ارتفاع {order.height}")
            dim_text = " × ".join(dims)
        order.dimensions_text = dim_text
        
    # رنگ و یراق‌آلات
    if 'body_color' in data:
        order.body_color = (data.get('body_color') or '').strip()
    if 'door_color' in data:
        order.door_color = (data.get('door_color') or '').strip()
    if 'sheet_thickness' in data:
        order.sheet_thickness = (data.get('sheet_thickness') or '').strip()
    if 'hinge_type' in data:
        order.hinge_type = (data.get('hinge_type') or '').strip()
    if 'door_drawer_config' in data:
        order.door_drawer_config = (data.get('door_drawer_config') or '').strip()
    if 'mirror_details' in data:
        order.mirror_details = (data.get('mirror_details') or '').strip()
    if 'box_details' in data:
        order.box_details = (data.get('box_details') or '').strip()
    if 'sink_type' in data:
        order.sink_type = (data.get('sink_type') or '').strip()
        
    # اولویت، تحویل و استادکار
    if data.get('priority'):
        order.priority = data.get('priority').strip()
    if 'promised_delivery_date' in data:
        order.promised_delivery_date = to_english_digits(data.get('promised_delivery_date') or '').strip()
    if 'assigned_worker' in data:
        order.assigned_worker = (data.get('assigned_worker') or '').strip()
    if 'special_notes' in data:
        order.special_notes = (data.get('special_notes') or '').strip()
        
    # پردازش تصاویر جدید در صورت آپلود
    for idx, key in enumerate(['image_1_file', 'image_2_file', 'image_3_file']):
        file = request.files.get(key)
        if file and file.filename:
            try:
                import io
                from PIL import Image
                img = Image.open(file.stream)
                if img.mode in ('RGBA', 'P'):
                    img = img.convert('RGB')
                max_dim = 1400
                if max(img.width, img.height) > max_dim:
                    img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format='JPEG', quality=80, optimize=True)
                b64 = base64.b64encode(buf.getvalue()).decode('utf-8')
                b64_str = f"data:image/jpeg;base64,{b64}"
                if idx == 0: order.image_1 = b64_str
                elif idx == 1: order.image_2 = b64_str
                elif idx == 2: order.image_3 = b64_str
            except Exception as e:
                app.logger.warning(f"Error processing updated order image {key}: {e}")
                
    # تصاویر ارسالی به صورت مستقیم/base64
    for idx, key in enumerate(['image_1', 'image_2', 'image_3']):
        if data.get(key):
            val = data.get(key).strip()
            if val.startswith('data:image'):
                if idx == 0: order.image_1 = val
                elif idx == 1: order.image_2 = val
                elif idx == 2: order.image_3 = val
                
    try:
        db.session.commit()
        log_activity(f"ویرایش سفارش کارگاهی {order.order_number} ({order.product_type} {order.model_name}) برای {order.customer_name}", user.full_name, "کارگاه")
        return jsonify({
            'success': True,
            'message': f'سفارش کارگاهی {order.order_number} با موفقیت ویرایش و ذخیره شد! ✏️',
            'order': order.to_dict()
        })
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': f'خطا در ویرایش سفارش: {str(e)}'}), 500


@workshop_bp.route('/api/workshop_orders/<int:order_id>/delete', methods=['POST', 'DELETE'])
def api_delete_workshop_order(order_id):
    """حذف سفارش کارگاه (فقط مدیریت یا فروشنده قبل از شروع ساخت)"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 401
        
    user = db.session.get(User, session['user_id'])
    order = db.session.get(CustomWorkshopOrder, order_id)
    if not order:
        return jsonify({'success': False, 'message': 'سفارش یافت نشد'}), 404
    
    if not (is_admin() or (order.seller_id == user.id and order.status == 'pending')):
        return jsonify({'success': False, 'message': 'امکان حذف سفارش شروع‌شده فقط برای مدیریت مجاز است.'}), 403
        
    ord_num = order.order_number
    try:
        db.session.delete(order)
        db.session.commit()
        log_activity(f"حذف سفارش کارگاهی {ord_num}", user.full_name, "کارگاه")
        return jsonify({'success': True, 'message': f'سفارش {ord_num} با موفقیت حذف گردید.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500


@workshop_bp.route('/workshop_orders/<int:order_id>/print')
def print_workshop_order(order_id):
    """برگه دستور ساخت و حواله فنی کارگاه (Print Job Sheet) با فرمت استاندارد A4/A5"""
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    order = db.session.get(CustomWorkshopOrder, order_id)
    if not order:
        return "سفارش مورد نظر یافت نشد.", 404
    settings = Settings.query.first() or Settings()
    
    return render_template('print_workshop_order.html', order=order, settings=settings)


@workshop_bp.route('/api/workshop_orders/<int:order_id>/share_text')
def api_share_workshop_order_text(order_id):
    """تولید متن خلاصه فنی سفارش جهت ارسال سریع در روبیکا، ایتا، بله یا واتساپ"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 401
        
    order = db.session.get(CustomWorkshopOrder, order_id)
    if not order:
        return jsonify({'success': False, 'message': 'سفارش یافت نشد'}), 404
        
    prio_fa = 'عادی' if order.priority == 'normal' else ('فوری 🔥' if order.priority == 'urgent' else 'بسیار فوری و اضطراری ⚡')
    
    text = f"""🛠 *حواله دستور ساخت کارگاه طهماسبی*
📌 *شماره سفارش:* {order.order_number}
📅 *تاریخ ثبت:* {order.shamsi_date}
👤 *مشتری:* {order.customer_name} {f'({order.customer_phone})' if order.customer_phone else ''}
🏬 *شعبه و فروشنده:* {order.shop.name if order.shop else ''} - {order.seller.full_name if order.seller else ''}
━━━━━━━━━━━━━━━━━━━
📦 *نوع کالا و مدل:* {order.product_type} {f'مدل {order.model_name}' if order.model_name else ''}
🔢 *تعداد سفارش:* {order.quantity or 1} عدد
📐 *ابعاد دقیق:* {order.dimensions_text or 'طبق الگو'}
🎨 *رنگ بدنه:* {order.body_color or 'سفید'}
🚪 *رنگ و طرح درب:* {order.door_color or 'سفید'}
🔩 *ورق و لولا:* {order.sheet_thickness} | {order.hinge_type}
🗄️ *چیدمان درب/کشو:* {order.door_drawer_config or 'استاندارد'}
🪞 *آینه و ملحقات:* {order.mirror_details or 'ندارد'}
📦 *باکس:* {order.box_details or 'ندارد'}
🚰 *سنگ روشویی:* {order.sink_type or 'بدون سنگ'}
━━━━━━━━━━━━━━━━━━━
🚨 *فوریت:* {prio_fa}
⏰ *مهلت تحویل:* {order.promised_delivery_date or 'تعیین نشده'}
👷 *استادکار کارگاه:* {order.assigned_worker or 'رضا ویسی'}
⚠️ *نکات حساس ساخت:* {order.special_notes or 'ندارد'}
"""
    return jsonify({
        'success': True,
        'order_number': order.order_number,
        'text': text.strip()
    })


