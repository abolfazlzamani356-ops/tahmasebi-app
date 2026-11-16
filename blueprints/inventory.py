# -*- coding: utf-8 -*-
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response
from blueprints.common import *

inventory_bp = Blueprint('inventory', __name__)

@inventory_bp.route('/inventory')
def inventory_view():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    ensure_workshop_shop()
    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter((Shop.tenant_id == tenant_id) | (Shop.id.in_([1, 2, 3]))).all()
    tenant_shop_ids = [s.id for s in shops] or [1, 2, 3]
    all_inventory = InventoryItem.query.filter(InventoryItem.shop_id.in_(tenant_shop_ids)).all()
    all_categories = Category.query.all()
    transfers = StockTransfer.query.filter(
        db.or_(StockTransfer.from_shop_id.in_(tenant_shop_ids), StockTransfer.to_shop_id.in_(tenant_shop_ids))
    ).order_by(StockTransfer.id.desc()).limit(25).all()
    search_q = request.args.get('search', '').strip()
    cat_query = ProductCatalog.query
    if search_q:
        s_filter = build_catalog_search_filter(ProductCatalog, search_q)
        if s_filter is not None:
            cat_query = cat_query.filter(s_filter)
        catalog_items = cat_query.order_by(ProductCatalog.brand, ProductCatalog.name).limit(120).all()
    else:
        catalog_items = ProductCatalog.query.order_by(ProductCatalog.brand, ProductCatalog.category, ProductCatalog.name).limit(60).all()
    total_catalog_count = ProductCatalog.query.count()

    # نگاشت سریع موجودی برای هر شعبه: (item_name, shop_id) -> {'id': ..., 'stock': ..., 'min_alert': ...}
    inventory_map = {}
    for inv in all_inventory:
        inventory_map[(inv.name, inv.shop_id)] = {
            'id': inv.id,
            'stock': inv.stock_quantity,
            'min_alert': inv.min_alert_stock
        }

    # برندهای متمایز کاتالوگ برای فیلتر
    distinct_brands = [
        b[0] for b in db.session.query(ProductCatalog.brand)
        .filter(ProductCatalog.brand != None, ProductCatalog.brand != '')
        .distinct()
        .order_by(ProductCatalog.brand)
        .all()
    ]
    ai_insights = get_inventory_ai_insights()

    return render_template(
        'inventory.html',
        all_inventory=all_inventory,
        shops=shops,
        all_categories=all_categories,
        transfers=transfers,
        ai_insights=ai_insights,
        catalog_items=catalog_items,
        total_catalog_count=total_catalog_count,
        inventory_map=inventory_map,
        distinct_brands=distinct_brands,
        all_brands=distinct_brands,
        search=search_q
    )


@inventory_bp.route('/admin/inventory/add', methods=['POST'])
def add_inventory_item():
    if not can_manage_stock():
        return redirect(url_for('login'))
    
    category_val = request.form.get('category')
    if category_val == '__custom__':
        category_val = request.form.get('custom_category_name', '').strip()
        if not category_val:
            category_val = 'سایر و متفرقه'
        if not Category.query.filter_by(name=category_val).first():
            db.session.add(Category(name=category_val))
            db.session.commit()
            
    buy_raw = request.form.get('buy_price', '').replace(',', '')
    sell_raw = request.form.get('sell_price', '').replace(',', '')
    item = InventoryItem(
        name=request.form.get('name'),
        category=category_val,
        shop_id=int(request.form.get('shop_id', 1)),
        stock_quantity=int(request.form.get('stock_quantity', 5)),
        min_alert_stock=int(request.form.get('min_alert_stock', 2)),
        buy_price=int(buy_raw) if (buy_raw and (is_admin() or can_manage_stock())) else 0,
        sell_price=int(sell_raw) if sell_raw else 0
    )
    db.session.add(item)
    db.session.commit()
    
    record_stock_change(item.id, item.shop_id, 'purchase_in', item.stock_quantity, 'INIT', session.get('full_name'), "موجودی اولیه")
    log_activity(f"افزودن کالای {item.name} به انبار", session.get('full_name'), "انبار")
    flash(f'کالای {item.name} با موفقیت در انبار ثبت گردید.', 'success')
    return redirect(url_for('inventory_view'))


@inventory_bp.route('/admin/inventory/edit/<int:item_id>', methods=['POST'])
def edit_inventory_item(item_id):
    if not can_manage_stock():
        return redirect(url_for('login'))
    item = InventoryItem.query.get_or_404(item_id)
    item.name = request.form.get('name')
    item.category = request.form.get('category')
    item.shop_id = int(request.form.get('shop_id'))
    old_qty = item.stock_quantity
    new_qty = int(request.form.get('stock_quantity', 0))
    item.stock_quantity = new_qty
    item.min_alert_stock = int(request.form.get('min_alert_stock', 2))
    
    if is_admin() or can_manage_stock():
        buy_raw = request.form.get('buy_price', '').replace(',', '')
        if buy_raw: item.buy_price = int(buy_raw)
    sell_raw = request.form.get('sell_price', '').replace(',', '')
    if sell_raw: item.sell_price = int(sell_raw)
    
    if new_qty != old_qty:
        record_stock_change(item.id, item.shop_id, 'adjustment', new_qty - old_qty, 'MANUAL_EDIT', session.get('full_name'), "ویرایش دستی انبار")

    db.session.commit()
    log_activity(f"ویرایش کالای {item.name} در انبار", session.get('full_name'), "انبار")
    flash(f'اطلاعات کالای {item.name} به‌روزرسانی شد.', 'success')
    return redirect(url_for('inventory_view'))


@inventory_bp.route('/admin/inventory/delete/<int:item_id>', methods=['POST'])
def delete_inventory_item(item_id):
    if not can_manage_stock():
        return redirect(url_for('login'))
    item = InventoryItem.query.get_or_404(item_id)
    item_name = item.name
    # قطع وابستگی فاکتورهای قبلی جهت حفظ یکپارچگی ارجاعات دیتابیس
    InvoiceItem.query.filter_by(inventory_item_id=item_id).update({'inventory_item_id': None})
    db.session.delete(item)
    db.session.commit()
    log_activity(f"حذف کالای {item_name} از انبار", session.get('full_name'), "انبار")
    flash(f'کالای {item_name} از انبار حذف گردید.', 'success')
    return redirect(url_for('inventory_view'))


@inventory_bp.route('/admin/inventory/stocktaking', methods=['POST'])
def stocktaking_adjust():
    if not can_manage_stock():
        return redirect(url_for('login'))
    item_id = int(request.form.get('item_id'))
    actual_stock = int(request.form.get('actual_stock', 0))
    reason = request.form.get('reason', 'انبارگردانی دوره‌ای')
    
    item = InventoryItem.query.get_or_404(item_id)
    diff = actual_stock - item.stock_quantity
    item.stock_quantity = actual_stock
    
    record_stock_change(item.id, item.shop_id, 'adjustment', diff, 'STOCKTAKING', session.get('full_name'), reason)
    log_activity(f"انبارگردانی کالای {item.name}: موجودی جدید {actual_stock} ({diff:+d})", session.get('full_name'), "انبار")
    flash(f'انبارگردانی کالای {item.name} با موفقیت ثبت شد.', 'success')
    return redirect(url_for('inventory_view'))


@inventory_bp.route('/api/inventory/quick_stock', methods=['POST'])
def api_quick_stock():
    """ثبت یا به‌روزرسانی آنی موجودی کالا در شعبه با کاتالوگ مرجع"""
    if not can_manage_stock():
        return jsonify({'success': False, 'message': 'شما دسترسی مجاز برای تغییر موجودی انبار را ندارید.'}), 403

    data = request.get_json(silent=True) or request.form
    catalog_id = safe_int(data.get('catalog_id'), None)
    name = (data.get('name') or '').strip()
    shop_id = safe_int(data.get('shop_id'), 1)
    new_stock = safe_int(data.get('stock_quantity'), 0)
    min_alert = safe_int(data.get('min_alert_stock'), 2)

    cat_p = ProductCatalog.query.get(catalog_id) if catalog_id else None
    if not name and cat_p:
        name = cat_p.name

    if not name:
        return jsonify({'success': False, 'message': 'نام کالا یافت نشد.'}), 400

    inv_item = InventoryItem.query.filter_by(name=name, shop_id=shop_id).first()
    if not cat_p:
        cat_p = ProductCatalog.query.filter_by(name=name).first()

    if not inv_item:
        inv_item = InventoryItem(
            name=name,
            category=cat_p.category if cat_p else 'عمومی',
            brand=cat_p.brand if cat_p else '',
            shop_id=shop_id,
            stock_quantity=0,
            min_alert_stock=min_alert,
            buy_price=cat_p.buy_price if cat_p else 0,
            sell_price=cat_p.sell_price if cat_p else 0
        )
        db.session.add(inv_item)
        db.session.commit()
        record_stock_change(inv_item.id, shop_id, 'adjustment', new_stock, 'STOCKTAKING', session.get('full_name', 'مدیریت'), 'تعیین اولیه موجودی از کاتالوگ')
    else:
        diff = new_stock - inv_item.stock_quantity
        inv_item.min_alert_stock = min_alert
        if cat_p:
            if inv_item.buy_price == 0 and cat_p.buy_price > 0:
                inv_item.buy_price = cat_p.buy_price
            if inv_item.sell_price == 0 and cat_p.sell_price > 0:
                inv_item.sell_price = cat_p.sell_price
            if not inv_item.brand and cat_p.brand:
                inv_item.brand = cat_p.brand
        db.session.commit()
        if diff != 0:
            record_stock_change(inv_item.id, shop_id, 'adjustment', diff, 'STOCKTAKING', session.get('full_name', 'مدیریت'), 'انبارگردانی سریع')

    # تعیین برچسب وضعیت
    if inv_item.stock_quantity <= 0:
        status_badge = 'out'
        status_text = 'ناموجود'
        badge_class = 'bg-rose-100 text-rose-800 border-rose-300'
    elif inv_item.stock_quantity <= inv_item.min_alert_stock:
        status_badge = 'low'
        status_text = f'هشدار کسری ({inv_item.stock_quantity})'
        badge_class = 'bg-amber-100 text-amber-800 border-amber-300'
    else:
        status_badge = 'available'
        status_text = f'موجود ({inv_item.stock_quantity})'
        badge_class = 'bg-emerald-100 text-emerald-800 border-emerald-300'

    return jsonify({
        'success': True,
        'item_id': inv_item.id,
        'name': inv_item.name,
        'shop_id': inv_item.shop_id,
        'stock_quantity': inv_item.stock_quantity,
        'min_alert_stock': inv_item.min_alert_stock,
        'status_badge': status_badge,
        'status_text': status_text,
        'badge_class': badge_class,
        'message': f'موجودی «{inv_item.name}» در شعبه {shop_id} با موفقیت {inv_item.stock_quantity} عدد ثبت شد.'
    })


@inventory_bp.route('/api/inventory/batch_quick_stock', methods=['POST'])
def api_batch_quick_stock():
    """ذخیره گروهی موجودی‌های تغییر یافته در صفحه"""
    if not can_manage_stock():
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 403

    data = request.get_json(silent=True) or {}
    items_list = data.get('items', [])
    shop_id = safe_int(data.get('shop_id'), 1)

    if not items_list:
        return jsonify({'success': False, 'message': 'هیچ ردیفی جهت ذخیره ارسال نشده است.'}), 400

    updated_count = 0
    for itm in items_list:
        name = (itm.get('name') or '').strip()
        new_stock = safe_int(itm.get('stock_quantity'), 0)
        min_alert = safe_int(itm.get('min_alert_stock'), 2)
        catalog_id = safe_int(itm.get('catalog_id'), None)

        cat_p = ProductCatalog.query.get(catalog_id) if catalog_id else None
        if not name and cat_p:
            name = cat_p.name

        if not name:
            continue

        inv_item = InventoryItem.query.filter_by(name=name, shop_id=shop_id).first()
        if not cat_p:
            cat_p = ProductCatalog.query.filter_by(name=name).first()

        if not inv_item:
            inv_item = InventoryItem(
                name=name,
                category=cat_p.category if cat_p else 'عمومی',
                brand=cat_p.brand if cat_p else '',
                shop_id=shop_id,
                stock_quantity=0,
                min_alert_stock=min_alert,
                buy_price=cat_p.buy_price if cat_p else 0,
                sell_price=cat_p.sell_price if cat_p else 0
            )
            db.session.add(inv_item)
            db.session.commit()
            record_stock_change(inv_item.id, shop_id, 'adjustment', new_stock, 'STOCKTAKING', session.get('full_name', 'مدیریت'), 'تعیین دسته‌جمعی موجودی')
            updated_count += 1
        else:
            diff = new_stock - inv_item.stock_quantity
            inv_item.min_alert_stock = min_alert
            db.session.commit()
            if diff != 0:
                record_stock_change(inv_item.id, shop_id, 'adjustment', diff, 'STOCKTAKING', session.get('full_name', 'مدیریت'), 'انبارگردانی دسته‌جمعی')
            updated_count += 1

    db.session.commit()
    return jsonify({
        'success': True,
        'updated_count': updated_count,
        'message': f'موجودی {updated_count} قلم کالا با موفقیت در شعبه {shop_id} به‌روزرسانی و ثبت شد.'
    })


@inventory_bp.route('/api/inventory/catalog-stock')
def api_inventory_catalog_stock():
    """ارسال سریع و بهینه اطلاعات کل کاتالوگ به همراه موجودی دو شعبه به صورت JSON فشرده"""
    if 'user_id' not in session:
        return jsonify([])
    
    is_admin_user = session.get('role') == 'admin'
    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    tenant_shop_ids = [s.id for s in shops] or [1, 2]
    shop_1_id = tenant_shop_ids[0] if len(tenant_shop_ids) > 0 else 1
    shop_2_id = tenant_shop_ids[1] if len(tenant_shop_ids) > 1 else (tenant_shop_ids[0] if len(tenant_shop_ids) > 0 else 2)

    all_inventory = InventoryItem.query.filter(InventoryItem.shop_id.in_(tenant_shop_ids)).all()
    inventory_map = {}
    for inv in all_inventory:
        inventory_map[(inv.name, inv.shop_id)] = {
            'id': inv.id,
            'stock': inv.stock_quantity,
            'min_alert': inv.min_alert_stock
        }
        
    catalog_items = ProductCatalog.query.order_by(ProductCatalog.brand, ProductCatalog.category, ProductCatalog.name).all()
    
    result = []
    for c in catalog_items:
        s1 = inventory_map.get((c.name, shop_1_id), {'stock': 0, 'min_alert': 2, 'id': 0})
        s2 = inventory_map.get((c.name, shop_2_id), {'stock': 0, 'min_alert': 2, 'id': 0})
        s3 = inventory_map.get((c.name, 3), {'stock': 0, 'min_alert': 2, 'id': 0})
        result.append({
            'id': c.id,
            'name': c.name,
            'category': c.category,
            'brand': c.brand or '',
            'code': c.code or '',
            'buy_price': c.buy_price if (is_admin_user or can_manage_stock()) else 0,
            'sell_price': c.sell_price,
            'stock_1': s1['stock'],
            'min_1': s1['min_alert'],
            'stock_2': s2['stock'],
            'min_2': s2['min_alert'],
            'stock_3': s3['stock'],
            'min_3': s3['min_alert']
        })
    return jsonify(result)


@inventory_bp.route('/api/catalog/quick_price', methods=['POST'])
def api_catalog_quick_price():
    """ویرایش درجا و سریع قیمت خرید و فروش کاتالوگ با همگام‌سازی لحظه‌ای انبار شعب"""
    if not can_manage_stock():
        return jsonify({'success': False, 'message': 'شما دسترسی مجاز برای تغییر قیمت‌های کاتالوگ را ندارید.'}), 403

    data = request.get_json(silent=True) or request.form
    catalog_id = safe_int(data.get('catalog_id') or data.get('item_id'), None)
    if not catalog_id:
        return jsonify({'success': False, 'message': 'شناسه کالا نامعتبر است.'}), 400

    item = ProductCatalog.query.get(catalog_id)
    if not item:
        return jsonify({'success': False, 'message': 'کالای مورد نظر در کاتالوگ یافت نشد.'}), 404

    buy_price = data.get('buy_price')
    sell_price = data.get('sell_price')
    sync_inventory = data.get('sync_inventory', True)
    if isinstance(sync_inventory, str):
        sync_inventory = sync_inventory.lower() in ['true', '1', 'yes']

    updated = False
    if buy_price is not None:
        item.buy_price = max(0, safe_int(buy_price, item.buy_price))
        updated = True

    if sell_price is not None:
        item.sell_price = max(0, safe_int(sell_price, item.sell_price))
        updated = True

    if updated and sync_inventory:
        InventoryItem.query.filter_by(name=item.name).update({
            'buy_price': item.buy_price,
            'sell_price': item.sell_price
        })

    db.session.commit()
    profit_margin = item.sell_price - item.buy_price
    margin_percent = round((profit_margin / item.sell_price * 100), 1) if item.sell_price > 0 else 0

    return jsonify({
        'success': True,
        'item_id': item.id,
        'catalog_id': item.id,
        'name': item.name,
        'buy_price': item.buy_price,
        'sell_price': item.sell_price,
        'profit_margin': profit_margin,
        'margin_percent': margin_percent,
        'message': f'قیمت کالای «{item.name}» با موفقیت ثبت و ذخیره شد.'
    })


@inventory_bp.route('/admin/catalog')
def catalog_view():
    """مشاهده و مدیریت کاتالوگ مرجع کالاها، قیمت خرید پایه و فروش مصوب"""
    if not can_manage_stock():
        return redirect(url_for('login'))
    
    search = request.args.get('search', '').strip()
    category_filter = request.args.get('category', '').strip()
    brand_filter = request.args.get('brand', '').strip()
    page = request.args.get('page', 1, type=int)
    per_page = 50
    
    query = ProductCatalog.query
    search_filter = build_catalog_search_filter(ProductCatalog, search) if search else None
    if search_filter is not None:
        query = query.filter(search_filter)
        
    strict_query = query
    if category_filter:
        strict_query = strict_query.filter_by(category=category_filter)
    if brand_filter:
        strict_query = strict_query.filter_by(brand=brand_filter)
        
    total_products = strict_query.count()
    has_fallback = False
    fallback_scope = None
    
    # جستجوی سلسله‌مراتبی هوشمند در صورت صفر بودن نتایج با فیلترهای محدودکننده
    if total_products == 0 and search and (category_filter or brand_filter):
        # گام ۱: جستجو در همان دسته‌بندی با رهاسازی فیلتر برند (مثلاً جستجوی شیرآلات از سایر برندها)
        if category_filter and brand_filter:
            cat_query = query.filter_by(category=category_filter)
            cat_count = cat_query.count()
            if cat_count > 0:
                query = cat_query
                total_products = cat_count
                has_fallback = True
                fallback_scope = 'category'

        # گام ۲: جستجو در همان برند با رهاسازی فیلتر دسته‌بندی
        if not has_fallback and brand_filter:
            brand_query = query.filter_by(brand=brand_filter)
            brand_count = brand_query.count()
            if brand_count > 0:
                query = brand_query
                total_products = brand_count
                has_fallback = True
                fallback_scope = 'brand'

        # گام ۳: جستجو در کل کاتالوگ بدون محدودیت برند و دسته‌بندی
        if not has_fallback:
            global_count = query.count()
            if global_count > 0:
                query = query
                total_products = global_count
                has_fallback = True
                fallback_scope = 'global'
            else:
                query = strict_query
    else:
        query = strict_query
        
    pagination = query.order_by(ProductCatalog.category, ProductCatalog.name).paginate(page=page, per_page=per_page, error_out=False)
    catalog_items = pagination.items

    all_categories = Category.query.all()
    all_brands = [b[0] for b in db.session.query(ProductCatalog.brand).distinct().order_by(ProductCatalog.brand).all() if b[0]]
    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    tenant_shop_ids = [s.id for s in shops] or [1, 2]
    
    # نگاشت سریع موجودی اقلام صفحه جاری برای هر شعبه جهت نمایش و تنظیم آنی
    item_names = [it.name for it in catalog_items]
    inv_records = InventoryItem.query.filter(InventoryItem.name.in_(item_names), InventoryItem.shop_id.in_(tenant_shop_ids)).all() if item_names else []
    inventory_map = {}
    for inv in inv_records:
        inventory_map[(inv.name, inv.shop_id)] = {
            'id': inv.id,
            'stock': inv.stock_quantity,
            'min_alert': inv.min_alert_stock
        }

    # آمارهای کلان کاتالوگ با کوئری مستقیم و بسیار سریع دیتابیس بدون سربار رم
    avg_margin_val = query.with_entities(func.avg(ProductCatalog.sell_price - ProductCatalog.buy_price)).scalar() or 0
    avg_profit_margin = int(avg_margin_val)
        
    return render_template(
        'catalog.html',
        catalog_items=catalog_items,
        pagination=pagination,
        page=page,
        all_categories=all_categories,
        all_brands=all_brands,
        shops=shops,
        inventory_map=inventory_map,
        total_products=total_products,
        avg_profit_margin=avg_profit_margin,
        search=search,
        category_filter=category_filter,
        brand_filter=brand_filter,
        has_fallback=has_fallback,
        fallback_scope=fallback_scope,
        is_admin=is_admin(),
        can_manage_stock=can_manage_stock()
    )


@inventory_bp.route('/admin/catalog/add', methods=['POST'])
def add_catalog_item():
    """افزودن کالای مرجع به کاتالوگ با قیمت خرید و فروش و موجودی اولیه شعب"""
    if not can_manage_stock():
        return redirect(url_for('login'))
        
    name = request.form.get('name', '').strip()
    category = request.form.get('category', 'عمومی').strip()
    brand = request.form.get('brand', '').strip()
    code = request.form.get('code', '').strip() or None
    
    buy_p = int(request.form.get('buy_price', '0').replace(',', '') or '0') if (is_admin() or can_manage_stock()) else 0
    sell_p = int(request.form.get('sell_price', '0').replace(',', '') or '0')
    description = request.form.get('description', '').strip()

    stock_shop1 = safe_int(request.form.get('stock_quantity_1'), 0)
    stock_shop2 = safe_int(request.form.get('stock_quantity_2'), 0)
    
    if not name:
        flash('نام کالا الزامی است.', 'error')
        return redirect(url_for('catalog_view'))
        
    # ثبت دسته بندی در صورت نبود
    if category and not Category.query.filter_by(name=category).first():
        db.session.add(Category(name=category))
        db.session.commit()
        
    new_prod = ProductCatalog(
        code=code,
        name=name,
        category=category,
        brand=brand,
        buy_price=buy_p,
        sell_price=sell_p,
        description=description
    )
    db.session.add(new_prod)
    db.session.commit()
    
    # ثبت خودکار موجودی اولیه در شعب در صورت ورود بار
    for s_id, s_qty in [(1, stock_shop1), (2, stock_shop2)]:
        if s_qty > 0:
            inv_it = InventoryItem.query.filter_by(name=name, shop_id=s_id).first()
            if not inv_it:
                inv_it = InventoryItem(
                    name=name,
                    category=category,
                    brand=brand,
                    shop_id=s_id,
                    stock_quantity=0,
                    min_alert_stock=2,
                    buy_price=buy_p,
                    sell_price=sell_p
                )
                db.session.add(inv_it)
                db.session.commit()
                record_stock_change(inv_it.id, s_id, 'purchase_in', s_qty, 'CATALOG_INIT', session.get('full_name', 'مدیریت'), 'ورود اولیه بار از کاتالوگ')
            else:
                record_stock_change(inv_it.id, s_id, 'purchase_in', s_qty, 'CATALOG_ADD', session.get('full_name', 'مدیریت'), 'افزایش موجودی اولیه از کاتالوگ')

    log_activity(f"ثبت کالای {name} در لیست قیمت مرجع (فروش: {sell_p:,})", session.get('full_name'), "کاتالوگ")
    flash(f'کالای «{name}» به لیست قیمت مرجع و انبار اضافه شد.', 'success')
    return redirect(request.referrer or url_for('inventory_view'))


@inventory_bp.route('/admin/catalog/edit/<int:item_id>', methods=['POST'])
def edit_catalog_item(item_id):
    """ویرایش مشخصات، قیمت‌ها و اصلاح دقیق موجودی کالا در شعب"""
    if not can_manage_stock():
        return redirect(url_for('login'))
        
    item = ProductCatalog.query.get_or_404(item_id)
    old_name = item.name
    item.name = request.form.get('name', item.name).strip()
    item.category = request.form.get('category', item.category).strip()
    item.brand = request.form.get('brand', '').strip()
    item.code = request.form.get('code', '').strip() or None
    
    if is_admin() or can_manage_stock():
        buy_p = request.form.get('buy_price', '').replace(',', '').strip()
        if buy_p: item.buy_price = int(buy_p)
    sell_p = request.form.get('sell_price', '').replace(',', '').strip()
    if sell_p: item.sell_price = int(sell_p)
    item.description = request.form.get('description', '').strip()

    # اگر نام کالا تغییر کرد، نام آن در اقلام انبار نیز همگام‌سازی شود
    if item.name != old_name:
        InventoryItem.query.filter_by(name=old_name).update({'name': item.name})

    # بروزرسانی و اصلاح موجودی شعب در صورت ارسال از فرم
    for s_id in [1, 2]:
        field_name = f'stock_quantity_{s_id}'
        if field_name in request.form and request.form.get(field_name).strip() != '':
            new_qty = safe_int(request.form.get(field_name), 0)
            inv_it = InventoryItem.query.filter_by(name=item.name, shop_id=s_id).first()
            if not inv_it:
                inv_it = InventoryItem(
                    name=item.name,
                    category=item.category,
                    brand=item.brand or '',
                    shop_id=s_id,
                    stock_quantity=0,
                    min_alert_stock=2,
                    buy_price=item.buy_price,
                    sell_price=item.sell_price
                )
                db.session.add(inv_it)
                db.session.commit()
                if new_qty > 0:
                    record_stock_change(inv_it.id, s_id, 'adjustment', new_qty, 'MANUAL_EDIT', session.get('full_name', 'مدیریت'), 'تعیین اولیه موجودی از ویرایش کاتالوگ')
            else:
                diff = new_qty - inv_it.stock_quantity
                inv_it.buy_price = item.buy_price
                inv_it.sell_price = item.sell_price
                inv_it.category = item.category
                inv_it.brand = item.brand or ''
                db.session.commit()
                if diff != 0:
                    record_stock_change(inv_it.id, s_id, 'adjustment', diff, 'MANUAL_EDIT', session.get('full_name', 'مدیریت'), 'اصلاح و ویرایش دستی موجودی از کاتالوگ')
    
    db.session.commit()
    log_activity(f"بروزرسانی مشخصات و موجودی {item.name}", session.get('full_name'), "کاتالوگ")
    flash(f'اطلاعات و موجودی «{item.name}» با موفقیت بروزرسانی شد.', 'success')
    return redirect(request.referrer or url_for('inventory_view'))


@inventory_bp.route('/admin/catalog/delete/<int:item_id>', methods=['POST'])
def delete_catalog_item(item_id):
    """حذف کالا از کاتالوگ مرجع"""
    if not can_manage_stock():
        return redirect(url_for('login'))
        
    item = ProductCatalog.query.get_or_404(item_id)
    name = item.name
    db.session.delete(item)
    db.session.commit()
    
    log_activity(f"حذف {name} از کاتالوگ مرجع", session.get('full_name'), "کاتالوگ")
    flash(f'کالای «{name}» از لیست قیمت حذف گردید.', 'warning')
    return redirect(request.referrer or url_for('inventory_view'))


@inventory_bp.route('/admin/catalog/delete_all', methods=['POST'])
def delete_all_catalog():
    """حذف کلیه کالاهای کاتالوگ یا یک دسته‌بندی خاص"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    cat_filter = request.form.get('category', 'all').strip()
    if cat_filter and cat_filter != 'all':
        deleted_count = ProductCatalog.query.filter_by(category=cat_filter).delete()
        msg = f'تمامی محصولات دسته‌بندی «{cat_filter}» ({deleted_count} قلم) از لیست قیمت حذف شدند.'
    else:
        deleted_count = ProductCatalog.query.delete()
        msg = f'تمامی محصولات کاتالوگ و لیست قیمت ({deleted_count} قلم کالا) با موفقیت پاکسازی شدند.'

    db.session.commit()
    log_activity(f"پاکسازی لیست کاتالوگ ({deleted_count} قلم - دسته: {cat_filter})", session.get('full_name'), "کاتالوگ")
    flash(msg, 'warning')
    return redirect(request.referrer or url_for('inventory_view'))


@inventory_bp.route('/admin/catalog/import_excel', methods=['POST'])
def import_catalog_excel():
    """بارگذاری دسته‌جمعی محصولات از فایل اکسل با محاسبه خودکار تخفیف خرید"""
    if not can_manage_stock():
        return redirect(url_for('login'))
        
    file = request.files.get('excel_file')
    if not file or not file.filename:
        flash('لطفاً یک فایل اکسل (.xlsx) معتبر انتخاب کنید.', 'error')
        return redirect(request.referrer or url_for('inventory_view'))

    default_cat = request.form.get('default_category', '').strip() or 'متفرقه'
    default_brand = request.form.get('default_brand', '').strip()
    discount_pct = float(request.form.get('discount_percent', '0').replace('%', '').strip() or '0')
    mult = (100.0 - discount_pct) / 100.0

    try:
        wb = openpyxl.load_workbook(file, data_only=True)
        sheet = wb.active
        
        headers = []
        for cell in sheet[1]:
            headers.append(str(cell.value or '').strip())

        name_idx = None
        sell_idx = None
        buy_idx = None
        cat_idx = None
        brand_idx = None
        code_idx = None

        for idx, h in enumerate(headers):
            h_clean = h.lower()
            if any(k in h_clean for k in ['نام', 'مدل', 'عنوان', 'کالا', 'name', 'title']):
                if name_idx is None: name_idx = idx
            elif any(k in h_clean for k in ['فروش', 'مصرف', 'قیمت مصوب', 'sell', 'price']):
                if sell_idx is None: sell_idx = idx
            elif any(k in h_clean for k in ['خرید', 'پایه', 'همکار', 'buy']):
                if buy_idx is None: buy_idx = idx
            elif any(k in h_clean for k in ['دسته', 'گروه', 'category']):
                if cat_idx is None: cat_idx = idx
            elif any(k in h_clean for k in ['برند', 'مارک', 'شرکت', 'brand']):
                if brand_idx is None: brand_idx = idx
            elif any(k in h_clean for k in ['کد', 'بارکد', 'code']):
                if code_idx is None: code_idx = idx

        if name_idx is None:
            name_idx = 0
        if sell_idx is None:
            sell_idx = 1 if len(headers) > 1 else 0

        imported_count = 0
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not any(row):
                continue
            name_val = str(row[name_idx] or '').strip() if name_idx < len(row) and row[name_idx] is not None else ''
            if not name_val:
                continue

            def parse_num(v):
                if v is None: return 0
                s = str(v).replace(',', '').replace('تومان', '').replace('ریال', '').strip()
                try:
                    return int(float(s))
                except:
                    return 0

            sell_val = parse_num(row[sell_idx]) if sell_idx is not None and sell_idx < len(row) else 0
            buy_val = parse_num(row[buy_idx]) if buy_idx is not None and buy_idx < len(row) else 0

            if buy_val == 0 and sell_val > 0 and discount_pct > 0:
                buy_val = int(sell_val * mult)

            cat_val = str(row[cat_idx] or '').strip() if cat_idx is not None and cat_idx < len(row) and row[cat_idx] else default_cat
            brand_val = str(row[brand_idx] or '').strip() if brand_idx is not None and brand_idx < len(row) and row[brand_idx] else default_brand
            code_val = str(row[code_idx] or '').strip() if code_idx is not None and code_idx < len(row) and row[code_idx] else None

            item = ProductCatalog.query.filter_by(name=name_val).first()
            if item:
                item.sell_price = sell_val
                item.buy_price = buy_val
                if cat_val: item.category = cat_val
                if brand_val: item.brand = brand_val
                if code_val: item.code = code_val
            else:
                db.session.add(ProductCatalog(
                    name=name_val,
                    category=cat_val,
                    brand=brand_val,
                    code=code_val,
                    buy_price=buy_val,
                    sell_price=sell_val,
                    description=f"ورود از اکسل (تخفیف: {discount_pct}%)"
                ))
            imported_count += 1

        db.session.commit()
        log_activity(f"ورود اکسل کاتالوگ ({imported_count} قلم)", session.get('full_name'), "کاتالوگ")
        flash(f'تعداد {imported_count} قلم کالا با موفقیت از فایل اکسل در سیستم بارگذاری و ذخیره شد.', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'خطا در پردازش فایل اکسل: {e}', 'error')

    return redirect(request.referrer or url_for('inventory_view'))


@inventory_bp.route('/admin/catalog/sample_excel')
def download_sample_excel():
    """دانلود قالب فایل اکسل نمونه جهت ورود کاتالوگ کالاها"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "محصولات"
    ws.sheet_view.rightToLeft = True

    headers = ["نام و مدل کامل کالا", "دسته‌بندی", "برند", "قیمت فروش (تومان)", "قیمت خرید (اختیاری)", "کد محصول"]
    ws.append(headers)

    samples = [
        ["گاز 5 شعله اخوان مدل GI-135", "گاز صفحه‌ای", "اخوان", 9800000, 7200000, "AK-135"],
        ["هود مخفی داتیس مدل 522", "هود", "داتیس", 8900000, 6500000, "DT-522"],
        ["سینک گرانیتی فونیکس دو لگن", "سینک", "فونیکس", 7500000, 5400000, "PH-200"],
        ["توالت فرنگی مروارید مدل کاتیا", "توالت فرنگی", "مروارید", 6200000, 4500000, "MR-KAT"],
    ]
    for row in samples:
        ws.append(row)

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return send_file(out, download_name="tahmasebi_catalog_sample.xlsx", as_attachment=True, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@inventory_bp.route('/admin/catalog/batch_price_update', methods=['POST'])
def batch_price_update():
    """آپدیت دسته‌جمعی و سریع قیمت‌ها بر اساس درصد تخفیف خرید برند، تغییر قیمت مصوب یا هر دو (پشتیبانی از فرم و JSON)"""
    is_json = (
        request.is_json
        or (request.headers.get('Accept') and 'application/json' in request.headers.get('Accept'))
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    )
    if not can_manage_stock():
        if is_json:
            return jsonify({'success': False, 'message': 'دسترسی فقط ویژه مدیریت و ادمین انبار است.'}), 403
        flash('دسترسی فقط ویژه مدیریت و ادمین انبار است.', 'danger')
        return redirect(url_for('login'))
        
    data = request.get_json(silent=True) or request.form
    target_brand = (data.get('target_brand') or '').strip()
    target_category = (data.get('target_category') or '').strip()
    update_type = data.get('update_type', 'buy_discount') # 'buy_discount', 'sell_percent', 'both'
    
    # درصد تخفیف خرید از لیست مصوب (مثلا ۲۸٪ برای آس)
    discount_pct = safe_float(data.get('discount_percent'), 0.0)
    # درصد تغییر قیمت مصرف‌کننده/مصوب (مثلاً +۱۰٪ یا -۵٪)
    sell_change_pct = safe_float(data.get('sell_change_percent'), 0.0)
    sync_inventory = data.get('sync_inventory', True)
    if isinstance(sync_inventory, str):
        sync_inventory = sync_inventory.lower() in ['true', '1', 'yes']
    sync_inventory = bool(sync_inventory)

    query = ProductCatalog.query
    applied_conditions = []
    
    if target_brand and target_brand != 'all':
        query = query.filter(ProductCatalog.brand == target_brand)
        applied_conditions.append(f"برند {target_brand}")
        
    if target_category and target_category != 'all':
        query = query.filter(ProductCatalog.category == target_category)
        applied_conditions.append(f"دسته {target_category}")
        
    if not applied_conditions:
        msg = 'لطفاً حداقل یک برند یا دسته‌بندی را برای آپدیت انتخاب فرمایید.'
        if is_json:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, 'warning')
        return redirect(request.referrer or url_for('catalog_view'))

    items = query.all()
    if not items:
        msg = 'هیچ کالایی با شرایط انتخابی یافت نشد.'
        if is_json:
            return jsonify({'success': False, 'message': msg}), 404
        flash(msg, 'warning')
        return redirect(request.referrer or url_for('catalog_view'))

    updated_count = 0
    user_name = session.get('full_name', 'مسئول انبار')

    for it in items:
        # ۱. تغییر قیمت فروش مصوب در صورت درخواست (مثلاً تورم یا تغییر لیست پایه)
        if update_type in ['sell_percent', 'both'] and sell_change_pct != 0:
            it.sell_price = max(0, int(it.sell_price * (1.0 + (sell_change_pct / 100.0))))

        # ۲. محاسبه بهای تمام شده خرید با درصد تخفیف (مثلاً ۲۸٪ کم شود)
        if update_type in ['buy_discount', 'both'] and discount_pct > 0:
            it.buy_price = max(0, int(it.sell_price * ((100.0 - discount_pct) / 100.0)))
            
        updated_count += 1
        
        # ۳. همگام‌سازی فوری قیمت‌های خرید و فروش در انبار فیزیکی تمام شعب
        if sync_inventory:
            InventoryItem.query.filter_by(name=it.name).update({
                'buy_price': it.buy_price,
                'sell_price': it.sell_price
            })

    db.session.commit()
    
    cond_desc = " و ".join(applied_conditions)
    log_msg = f"آپدیت دسته‌جمعی قیمت‌ها: {cond_desc} ({updated_count} قلم) - تخفیف خرید: {discount_pct}٪ | تغییر فروش: {sell_change_pct:+}%"
    log_activity(log_msg, user_name, "کاتالوگ")
    success_msg = f'✅ قیمت‌های {updated_count} قلم کالا در «{cond_desc}» با موفقیت آپدیت و در انبار کلیه شعب اعمال شد.'
    
    if is_json:
        return jsonify({
            'success': True,
            'updated_count': updated_count,
            'applied_conditions': applied_conditions,
            'target_brand': target_brand,
            'target_category': target_category,
            'discount_percent': discount_pct,
            'sell_change_percent': sell_change_pct,
            'message': success_msg
        })
        
    flash(success_msg, 'success')
    return redirect(request.referrer or url_for('catalog_view'))


@inventory_bp.route('/api/catalog/search')
def api_catalog_search():
    """جستجوی سریع محصولات برای پرکردن خودکار قیمت خرید و فروش هنگام فاکتور زدن با نرمال‌سازی فارسی/عربی و چندکلمه‌ای"""
    q = request.args.get('q', '').strip()
    limit = min(safe_int(request.args.get('limit'), 100), 200)
    query = ProductCatalog.query
    if q:
        search_filter = build_catalog_search_filter(ProductCatalog, q)
        if search_filter is not None:
            query = query.filter(search_filter)
    items = query.order_by(ProductCatalog.name).limit(limit).all()
    return jsonify([i.to_dict() for i in items])


@inventory_bp.route('/api/barcode/lookup')
def api_barcode_lookup():
    """استعلام فوری بارکدخوان جهت ثبت آنی کالا در فاکتور با صدای بیپ بارکدخوان"""
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    code = to_english_digits(request.args.get('code', '')).strip()
    shop_id = session.get('shop_id', 1)
    if not code:
        return jsonify({'found': False})
    
    # اول در انبار فیزیکی این شعبه جستجو شود
    inv_item = InventoryItem.query.filter_by(shop_id=shop_id).filter(
        (InventoryItem.barcode == code) | (InventoryItem.code == code)
    ).first()
    if inv_item:
        return jsonify({
            'found': True,
            'source': 'inventory',
            'inventory_item_id': inv_item.id,
            'name': inv_item.name,
            'category': inv_item.category,
            'brand': inv_item.brand or '',
            'sell_price': inv_item.sell_price,
            'stock_quantity': inv_item.stock_quantity
        })
        
    # در صورت عدم وجود در انبار، در کاتالوگ جامع جستجو شود
    cat_item = ProductCatalog.query.filter(
        (ProductCatalog.barcode == code) | (ProductCatalog.code == code)
    ).first()
    if cat_item:
        return jsonify({
            'found': True,
            'source': 'catalog',
            'inventory_item_id': None,
            'name': cat_item.name,
            'category': cat_item.category,
            'brand': cat_item.brand or '',
            'sell_price': cat_item.sell_price,
            'stock_quantity': 0
        })
        
    return jsonify({'found': False})


@inventory_bp.route('/admin/catalog/faucet_wizard', methods=['POST'])
def faucet_wizard():
    """ثبت خودکار ۴ تکه شیرآلات به همراه ست کامل با کسر درصد تخفیف همکاری از قیمت فروش"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    model_name = normalize_persian_text(request.form.get('model_name', '')).strip()
    brand = request.form.get('brand', 'آس (ABS)').strip()
    color = normalize_persian_text(request.form.get('color', '')).strip()
    discount_pct = safe_float(request.form.get('discount_percent'), 28.0)
    discount_multiplier = (100.0 - discount_pct) / 100.0

    if not model_name:
        flash('نام مدل شیرآلات الزامی است.', 'error')
        return redirect(request.referrer or url_for('inventory_view'))

    parts = [
        ('دوش', safe_int(request.form.get('price_shower'), 0)),
        ('آفتابه (توالت)', safe_int(request.form.get('price_toilet'), 0)),
        ('روشویی', safe_int(request.form.get('price_basin'), 0)),
        ('ظرفشویی', safe_int(request.form.get('price_kitchen'), 0)),
    ]
    tall_basin = safe_int(request.form.get('price_tall_basin'), 0)
    if tall_basin > 0:
        parts.append(('روشویی پایه بلند', tall_basin))

    full_set_price = safe_int(request.form.get('price_full_set'), 0)
    
    created_count = 0
    calculated_full_set_sell = 0

    for part_title, sell_p in parts:
        if sell_p > 0:
            buy_p = int(sell_p * discount_multiplier)
            calculated_full_set_sell += sell_p
            
            full_item_name = f"شیر {part_title} مدل {model_name} {color} {brand}".strip()
            
            existing = ProductCatalog.query.filter_by(name=full_item_name).first()
            if existing:
                existing.buy_price = buy_p
                existing.sell_price = sell_p
                existing.category = 'شیرآلات'
                existing.brand = brand
            else:
                db.session.add(ProductCatalog(
                    name=full_item_name,
                    category='شیرآلات',
                    brand=brand,
                    buy_price=buy_p,
                    sell_price=sell_p,
                    description=f"شیر {part_title} - تخفیف خرید {discount_pct}%"
                ))
            created_count += 1

    # ایجاد یا بروزرسانی ست کامل
    final_full_set_sell = full_set_price if full_set_price > 0 else calculated_full_set_sell
    if final_full_set_sell > 0:
        full_set_buy = int(final_full_set_sell * discount_multiplier)
        full_set_name = f"ست کامل ۴ تکه شیرآلات {model_name} {color} {brand}".strip()
        existing_set = ProductCatalog.query.filter_by(name=full_set_name).first()
        if existing_set:
            existing_set.buy_price = full_set_buy
            existing_set.sell_price = final_full_set_sell
            existing_set.category = 'شیرآلات'
            existing_set.brand = brand
        else:
            db.session.add(ProductCatalog(
                name=full_set_name,
                category='شیرآلات',
                brand=brand,
                buy_price=full_set_buy,
                sell_price=final_full_set_sell,
                description=f"ست ۴ تکه (دوش، توالت، روشویی، سینک) - تخفیف خرید {discount_pct}%"
            ))
        created_count += 1

    db.session.commit()
    log_activity(f"ثبت گروهی شیرآلات مدل {model_name} {color} ({created_count} قلم کالا با تخفیف {discount_pct}%)", session.get('full_name'), "کاتالوگ")
    flash(f'تعداد {created_count} قلم از ست شیرآلات «{model_name} {color}» با کسر {discount_pct}% تخفیف خرید در سیستم ثبت گردید.', 'success')
    return redirect(request.referrer or url_for('inventory_view'))


@inventory_bp.route('/admin/catalog/seed_abs_faucets', methods=['POST'])
def seed_abs_faucets():
    """بارگذاری مستقیم کلیه مدل‌های شیرآلات آس (ABS) طبق لیست قیمت رسمی کارخانه با تخفیف ۲۸٪"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))

    from abs_catalog_data import generate_all_abs_items
    abs_items = generate_all_abs_items(28.0)
    total_added = 0
    for itm in abs_items:
        item = ProductCatalog.query.filter_by(name=itm['name']).first()
        if item:
            item.buy_price = itm['buy_price']
            item.sell_price = itm['sell_price']
            item.category = itm['category']
            item.brand = itm['brand']
            item.description = itm['description']
        else:
            db.session.add(ProductCatalog(
                name=itm['name'],
                category=itm['category'],
                brand=itm['brand'],
                buy_price=itm['buy_price'],
                sell_price=itm['sell_price'],
                description=itm['description']
            ))
        total_added += 1

    db.session.commit()
    log_activity(f"بارگذاری کاتالوگ کامل شیرآلات آس ({total_added} قلم کالا با تخفیف ۲۸٪)", session.get('full_name'), "کاتالوگ")
    flash(f'🎉 تعداد {total_added} قلم کالا و ست شیرآلات آس با تخفیف ۲۸٪ خرید در سیستم ثبت گردید.', 'success')
    return redirect(request.referrer or url_for('inventory_view'))


@inventory_bp.route('/transfer/request', methods=['POST'])
def request_transfer():
    is_json = request.is_json or (request.headers.get('Accept') and 'application/json' in request.headers.get('Accept'))
    if 'user_id' not in session:
        if is_json:
            return jsonify({'success': False, 'message': 'لطفاً وارد سیستم شوید.'}), 401
        return redirect(url_for('login'))
        
    data = request.get_json(silent=True) or request.form
    item_name = (data.get('item_name') or '').strip()
    if not item_name:
        if is_json:
            return jsonify({'success': False, 'message': 'نام کالا الزامی است.'}), 400
        flash('نام کالا الزامی است.', 'error')
        return redirect(url_for('inventory_view'))
        
    from_shop_id = safe_int(data.get('from_shop_id'), 1)
    default_to = 2 if from_shop_id == 1 else 1
    to_shop_id = safe_int(data.get('to_shop_id'), default_to)
    if from_shop_id == to_shop_id:
        msg = 'مبدا و مقصد انتقال نمی‌توانند یکسان باشند.'
        if is_json:
            return jsonify({'success': False, 'message': msg}), 400
        flash(msg, 'warning')
        return redirect(url_for('inventory_view'))

    quantity = max(1, safe_int(data.get('quantity'), 1))
    auto_approve = bool(data.get('auto_approve') in [True, 1, '1', 'true']) and can_manage_stock()
    
    now_j = jdatetime.datetime.now().strftime("%Y/%m/%d - %H:%M:%S")
    st = StockTransfer(
        item_name=item_name,
        from_shop_id=from_shop_id,
        to_shop_id=to_shop_id,
        quantity=quantity,
        status='accepted' if auto_approve else 'pending',
        requested_by=session.get('full_name', 'پرسنل'),
        shamsi_date_time=now_j
    )
    db.session.add(st)
    db.session.flush()

    if auto_approve:
        src_item = InventoryItem.query.filter_by(name=st.item_name, shop_id=st.from_shop_id).first()
        dst_item = InventoryItem.query.filter_by(name=st.item_name, shop_id=st.to_shop_id).first()
        if not src_item:
            cat_match = ProductCatalog.query.filter_by(name=st.item_name).first()
            src_item = InventoryItem(
                name=st.item_name,
                category=dst_item.category if dst_item else (cat_match.category if cat_match else 'عمومی'),
                brand=dst_item.brand if dst_item else (cat_match.brand if cat_match else ''),
                shop_id=st.from_shop_id,
                stock_quantity=0,
                min_alert_stock=2,
                buy_price=dst_item.buy_price if dst_item else (cat_match.buy_price if cat_match else 0),
                sell_price=dst_item.sell_price if dst_item else (cat_match.sell_price if cat_match else 0)
            )
            db.session.add(src_item)
            db.session.flush()
        record_stock_change(src_item.id, st.from_shop_id, 'transfer_out', -st.quantity, f'TR-{st.id}', session.get('full_name'), f"انتقال به واحد {st.to_shop_id}", commit=False)
        if not dst_item:
            cat_match = ProductCatalog.query.filter_by(name=st.item_name).first()
            dst_item = InventoryItem(
                name=st.item_name,
                category=src_item.category if src_item else (cat_match.category if cat_match else 'عمومی'),
                brand=src_item.brand if src_item else (cat_match.brand if cat_match else ''),
                shop_id=st.to_shop_id,
                stock_quantity=0,
                min_alert_stock=2,
                buy_price=src_item.buy_price if src_item else (cat_match.buy_price if cat_match else 0),
                sell_price=src_item.sell_price if src_item else (cat_match.sell_price if cat_match else 0)
            )
            db.session.add(dst_item)
            db.session.flush()
        record_stock_change(dst_item.id, st.to_shop_id, 'transfer_in', st.quantity, f'TR-{st.id}', session.get('full_name'), f"انتقال از واحد {st.from_shop_id}", commit=False)

    db.session.commit()
    log_activity(f"ثبت حواله انتقال {st.quantity} عدد {st.item_name} از واحد {from_shop_id} به واحد {to_shop_id} (وضعیت: {st.status})", session.get('full_name'), "انبار")

    if is_json:
        return jsonify({
            'success': True,
            'transfer_id': st.id,
            'status': st.status,
            'message': f'حواله انتقال {st.quantity} عدد «{st.item_name}» با موفقیت ثبت شد.'
        })

    flash(f'حواله انتقال {st.quantity} عدد «{st.item_name}» با موفقیت ثبت شد.', 'success')
    return redirect(url_for('inventory_view'))


@inventory_bp.route('/transfer/approve/<int:transfer_id>', methods=['POST'])
def approve_transfer(transfer_id):
    if not can_manage_stock():
        flash('شما دسترسی تایید انتقال کالا را ندارید.', 'error')
        return redirect(url_for('inventory_view'))

    st = StockTransfer.query.get_or_404(transfer_id)
    if st.status != 'pending':
        flash('این درخواست قبلاً تعیین تکلیف شده است.', 'warning')
        return redirect(url_for('inventory_view'))

    src_item = InventoryItem.query.filter_by(name=st.item_name, shop_id=st.from_shop_id).first()
    dst_item = InventoryItem.query.filter_by(name=st.item_name, shop_id=st.to_shop_id).first()

    # کسر از مبدا
    if not src_item:
        cat_match = ProductCatalog.query.filter_by(name=st.item_name).first()
        src_item = InventoryItem(
            name=st.item_name,
            category=dst_item.category if dst_item else (cat_match.category if cat_match else 'عمومی'),
            brand=dst_item.brand if dst_item else (cat_match.brand if cat_match else ''),
            shop_id=st.from_shop_id,
            stock_quantity=0,
            min_alert_stock=2,
            buy_price=dst_item.buy_price if dst_item else (cat_match.buy_price if cat_match else 0),
            sell_price=dst_item.sell_price if dst_item else (cat_match.sell_price if cat_match else 0)
        )
        db.session.add(src_item)
        db.session.flush()
    record_stock_change(src_item.id, st.from_shop_id, 'transfer_out', -st.quantity, f'TR-{st.id}', session.get('full_name'), f"انتقال به شعبه {st.to_shop_id}", commit=False)

    # افزودن به مقصد
    if not dst_item:
        cat_match = ProductCatalog.query.filter_by(name=st.item_name).first()
        dst_item = InventoryItem(
            name=st.item_name,
            category=src_item.category if src_item else (cat_match.category if cat_match else 'عمومی'),
            brand=src_item.brand if src_item else (cat_match.brand if cat_match else ''),
            shop_id=st.to_shop_id,
            stock_quantity=0,
            min_alert_stock=2,
            buy_price=src_item.buy_price if src_item else (cat_match.buy_price if cat_match else 0),
            sell_price=src_item.sell_price if src_item else (cat_match.sell_price if cat_match else 0)
        )
        db.session.add(dst_item)
        db.session.flush()

    record_stock_change(dst_item.id, st.to_shop_id, 'transfer_in', st.quantity, f'TR-{st.id}', session.get('full_name'), f"انتقال از شعبه {st.from_shop_id}", commit=False)

    st.status = 'accepted'
    db.session.commit()
    log_activity(f"تایید و انجام انتقال {st.quantity} عدد {st.item_name} از شعبه {st.from_shop_id} به {st.to_shop_id}", session.get('full_name'), "انبار")
    flash(f'انتقال «{st.item_name}» به تعداد {st.quantity} عدد با موفقیت تایید و در انبار هر دو شعبه اعمال شد.', 'success')
    return redirect(url_for('inventory_view'))


@inventory_bp.route('/transfer/reject/<int:transfer_id>', methods=['POST'])
def reject_transfer(transfer_id):
    if not can_manage_stock():
        flash('شما دسترسی رد انتقال کالا را ندارید.', 'error')
        return redirect(url_for('inventory_view'))

    st = StockTransfer.query.get_or_404(transfer_id)
    if st.status != 'pending':
        flash('این درخواست قبلاً تعیین تکلیف شده است.', 'warning')
        return redirect(url_for('inventory_view'))

    st.status = 'rejected'
    db.session.commit()
    log_activity(f"رد درخواست انتقال {st.quantity} عدد {st.item_name} از شعبه {st.from_shop_id} به {st.to_shop_id}", session.get('full_name'), "انبار")
    flash(f'درخواست انتقال «{st.item_name}» رد شد.', 'warning')
    return redirect(url_for('inventory_view'))


@inventory_bp.route('/warehouse/purchases', methods=['GET'])
def warehouse_purchases_view():
    """مشاهده و ثبت فاکتورهای خرید انبار/مجموعه توسط ادمین انبار و مدیریت"""
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    user = User.query.get(session['user_id'])
    can_access = bool(user and (user.role == 'admin' or getattr(user, 'can_manage_inventory', False)))
    if not can_access:
        flash('دسترسی به بخش خریدهای انبار و کسر از دخل فقط برای مدیریت و مسئول خرید/انباردار مجاز است.', 'warning')
        return redirect(url_for('seller_dashboard'))
        
    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    tenant_shop_ids = [s.id for s in shops] or [1, 2]
    
    bank_accounts = BankAccount.query.filter_by(tenant_id=tenant_id, is_active=True).all()
    purchases = PurchaseInvoice.query.filter(PurchaseInvoice.shop_id.in_(tenant_shop_ids)).order_by(PurchaseInvoice.id.desc()).limit(100).all()
    
    now_j = jdatetime.datetime.now()
    today_purchases = [p for p in purchases if p.shamsi_year == now_j.year and p.shamsi_month == now_j.month and p.shamsi_day == now_j.day]
    today_total = sum(p.total_amount for p in today_purchases)
    today_from_cash = sum(p.total_amount for p in today_purchases if p.payment_source == 'shop_cash')
    
    return render_template(
        'warehouse_purchases.html',
        purchases=purchases,
        shops=shops,
        bank_accounts=bank_accounts,
        today_total=today_total,
        today_from_cash=today_from_cash,
        today_shamsi=now_j.strftime("%Y/%m/%d"),
        current_user=user
    )


@inventory_bp.route('/warehouse/purchase/add', methods=['POST'])
def add_warehouse_purchase():
    """ثبت خرید جدید توسط مسئول انبار/مدیر با امکان کسر مستقیم از دخل شعبه"""
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    user = User.query.get(session['user_id'])
    if not (user and (user.role == 'admin' or getattr(user, 'can_manage_inventory', False))):
        flash('شما دسترسی ثبت خرید انبار را ندارید.', 'danger')
        return redirect(url_for('seller_dashboard'))
        
    now_j = jdatetime.datetime.now()
    title = request.form.get('title', '').strip()
    supplier_name = request.form.get('supplier_name', '').strip() or 'تامین‌کننده بازار'
    supplier_phone = request.form.get('supplier_phone', '').strip()
    total_amount = safe_int(request.form.get('total_amount'), 0)
    payment_source = request.form.get('payment_source', 'shop_cash')
    bank_account_id = safe_int(request.form.get('bank_account_id'), None)
    shop_id = safe_int(request.form.get('shop_id'), session.get('shop_id', 1))
    items_desc = request.form.get('items_desc', '').strip()
    notes = request.form.get('notes', '').strip()
    
    if not title or total_amount <= 0:
        flash('عنوان خرید و مبلغ کل باید به درستی وارد شوند.', 'warning')
        return redirect(request.referrer or url_for('warehouse_purchases_view'))
        
    # شماره فاکتور خرید یکتا
    rand_suffix = random.randint(1000, 9999)
    purchase_number = f"PUR-{now_j.year}{now_j.month:02d}{now_j.day:02d}-{rand_suffix}"
    
    # پردازش عکس فاکتور فیزیکی خرید (در صورت آپلود)
    factor_image_data = None
    factor_file = request.files.get('factor_image')
    if factor_file and factor_file.filename:
        try:
            f_bytes = factor_file.read()
            ext = factor_file.filename.rsplit('.', 1)[-1].lower() if '.' in factor_file.filename else 'jpg'
            factor_image_data = f"data:image/{ext};base64," + base64.b64encode(f_bytes).decode('utf-8')
        except Exception as img_err:
            app.logger.warning(f"Purchase invoice image error: {img_err}")
            
    purchase = PurchaseInvoice(
        purchase_number=purchase_number,
        supplier_name=supplier_name,
        supplier_phone=supplier_phone,
        title=title,
        total_amount=total_amount,
        payment_source=payment_source,
        bank_account_id=bank_account_id if payment_source == 'bank_account' else None,
        shop_id=shop_id,
        user_id=user.id,
        items_desc=items_desc,
        factor_image=factor_image_data,
        shamsi_year=now_j.year,
        shamsi_month=now_j.month,
        shamsi_day=now_j.day,
        shamsi_date_time=now_j.strftime("%Y/%m/%d - %H:%M:%S"),
        notes=notes
    )
    db.session.add(purchase)
    
    # اگر از دخل پرداخت شده، یک رکورد هزینه سیستمی متناظر هم برای شفافیت ثبت شود
    if payment_source == 'shop_cash':
        exp = Expense(
            title=f"خرید انبار: {title} ({purchase_number})",
            amount=total_amount,
            category='خرید کالا و انبار',
            shamsi_year=now_j.year,
            shamsi_month=now_j.month,
            shamsi_date_time=now_j.strftime("%Y/%m/%d - %H:%M:%S"),
            shop_id=shop_id,
            created_by=user.full_name
        )
        db.session.add(exp)
        
    db.session.commit()
    
    payment_label = 'کسر از دخل مغازه' if payment_source == 'shop_cash' else 'حساب بانکی'
    log_activity(f"ثبت فاکتور خرید {purchase_number} به مبلغ {total_amount:,} تومان ({payment_label}) توسط {user.full_name}", user.full_name, "انبار / مالی")
    flash(f'فاکتور خرید «{title}» با شماره {purchase_number} با موفقیت ثبت شد ({payment_label}).', 'success')
    return redirect(url_for('warehouse_purchases_view'))


@inventory_bp.route('/warehouse/purchase/delete/<int:purchase_id>', methods=['POST'])
def delete_warehouse_purchase(purchase_id):
    """حذف فاکتور خرید توسط مدیر کل"""
    if not has_vanity_production_access():
        return jsonify({'success': False, 'message': 'غیرمجاز'}), 403
    p = PurchaseInvoice.query.get_or_404(purchase_id)
    num = p.purchase_number
    db.session.delete(p)
    db.session.commit()
    log_activity(f"حذف فاکتور خرید {num}", session.get('full_name'), "انبار / مالی")
    flash(f'فاکتور خرید شماره {num} حذف شد.', 'warning')
    return redirect(url_for('warehouse_purchases_view'))


