# -*- coding: utf-8 -*-
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response
from blueprints.common import *

pos_bp = Blueprint('pos', __name__)

@pos_bp.route('/demo/pos')
@pos_bp.route('/pos')
def pos_v2_view():
    """صندوق فروشگاهی لمسی نسل جدید Vue 3 + Tailwind با سرعت آنی و طراحی تاچ‌فرندلی"""
    if 'user_id' not in session:
        return redirect(url_for('login'))
    return render_template('pos_demo.html')


@pos_bp.route('/invoice/add', methods=['POST'])
def add_invoice():
    is_json = request.is_json or (request.content_type and 'application/json' in request.content_type)
    if 'user_id' not in session:
        if is_json:
            return jsonify({'success': False, 'error': 'Unauthorized'}), 401
        return redirect(url_for('login'))

    req_json = request.get_json(silent=True) or {} if is_json else {}

    user = User.query.get(session['user_id'])
    shop_id = session.get('shop_id') or (user.shop_id if user else None) or 1
    # Allow shop selection from request
    req_shop = safe_int(req_json.get('shop_id') or req_json.get('target_shop_id') or request.form.get('shop_id') or request.form.get('target_shop_id'), 0)
    if req_shop > 0:
        shop_id = req_shop
    elif user and user.role == 'admin':
        admin_target_shop = safe_int(request.form.get('target_shop_id'), 0)
        if admin_target_shop > 0:
            shop_id = admin_target_shop

    try:
        now_j = jdatetime.datetime.now()
        doc_status = (req_json.get('doc_status') or req_json.get('invoice_type') or request.form.get('doc_status', 'final')).strip()
        inv_type = 'return' if doc_status == 'return' else 'sale'
        status = 'proforma' if doc_status == 'proforma' else 'final'
        
        exact_date_time = now_j.strftime("%Y/%m/%d - %H:%M:%S")
        customer_name = (req_json.get('customer_name') or request.form.get('customer_name', '')).strip() or 'مشتری محترم'
        customer_phone = (req_json.get('customer_phone') or request.form.get('customer_phone', '')).strip()
        
        # ثبت یا دریافت مشتری در CRM
        customer = get_or_create_customer(customer_name, customer_phone)
        
        seller_id = safe_int(req_json.get('seller_id'), session.get('user_id'))
        second_seller = req_json.get('second_seller_id') or request.form.get('second_seller_id')
        second_seller_id = safe_int(second_seller, None) if second_seller and str(second_seller) != 'none' else None
        
        # شماره فاکتور - بررسی یکتایی و تولید هوشمند در صورت عدم ورود یا تکراری بودن
        invoice_number = (req_json.get('invoice_number') or request.form.get('invoice_number', '')).strip()
        if invoice_number:
            existing_inv = Invoice.query.filter_by(invoice_number=invoice_number).first()
            if existing_inv:
                seller_name = existing_inv.seller.full_name if existing_inv.seller else 'نامشخص'
                shop_name = existing_inv.shop.name if existing_inv.shop else f'شعبه {existing_inv.shop_id}'
                err_msg = f'شماره فاکتور «{invoice_number}» قبلاً در سامانه ثبت شده است (توسط {seller_name} در {shop_name} - تاریخ {existing_inv.shamsi_date_time})! لطفاً شماره فاکتور دیگری وارد فرمایید.'
                if is_json:
                    return jsonify({
                        'success': False,
                        'error': err_msg,
                        'collision': {
                            'invoice_id': existing_inv.id,
                            'invoice_number': existing_inv.invoice_number,
                            'seller_name': seller_name,
                            'shop_name': shop_name,
                            'shamsi_date_time': existing_inv.shamsi_date_time
                        }
                    }), 400
                flash(err_msg, 'warning')
                return redirect(request.referrer or url_for('seller_dashboard'))
        else:
            base_inv = f"INV-{now_j.year}{now_j.month:02d}{now_j.day:02d}"
            rand_code = random.randint(1000, 9999)
            invoice_number = f"{base_inv}-{rand_code}"
            while Invoice.query.filter_by(invoice_number=invoice_number).first() or StockLog.query.filter_by(reference_id=invoice_number).first():
                rand_code = random.randint(1000, 99999)
                invoice_number = f"{base_inv}-{rand_code}"

        # دریافت مبالغ پرداخت با safe_int (5-way split payment)
        total_amount = safe_int(req_json.get('total_amount') or request.form.get('total_amount'), 0)
        paid_pos = safe_int(req_json.get('paid_pos') or req_json.get('paid_amount') or request.form.get('paid_pos') or request.form.get('paid_amount'), 0)
        paid_card = safe_int(req_json.get('paid_card') or request.form.get('paid_card'), 0)
        paid_cash = safe_int(req_json.get('paid_cash') or request.form.get('paid_cash'), 0)
        paid_cheque = safe_int(req_json.get('paid_cheque') or request.form.get('paid_cheque'), 0)
        
        # چک‌های صیادی چندگانه
        cheques_to_create = []
        if is_json and 'cheques' in req_json and isinstance(req_json['cheques'], list):
            for chk in req_json['cheques']:
                sayad_val = str(chk.get('sayad') or chk.get('sayad_number') or '').strip()
                chk_amt = safe_int(chk.get('amount'), 0)
                chk_bank = str(chk.get('bank') or chk.get('bank_name') or 'نامشخص').strip()
                chk_due = str(chk.get('due_date') or chk.get('due_shamsi_date') or 'نامشخص').strip()
                if sayad_val or chk_amt > 0:
                    cheques_to_create.append({
                        'sayad': sayad_val or 'ثبت در صندوق',
                        'bank': chk_bank,
                        'amount': chk_amt,
                        'due_date': chk_due
                    })
        else:
            cheque_sayads = request.form.getlist('cheque_sayad[]') or request.form.getlist('cheque_numbers[]') or (req_json.get('cheque_numbers[]') if is_json else []) or []
            cheque_banks = request.form.getlist('cheque_bank[]') or request.form.getlist('cheque_banks[]') or (req_json.get('cheque_banks[]') if is_json else []) or []
            cheque_amounts = request.form.getlist('cheque_amount[]') or request.form.getlist('cheque_amounts[]') or (req_json.get('cheque_amounts[]') if is_json else []) or []
            cheque_due_dates = request.form.getlist('cheque_due_date[]') or request.form.getlist('cheque_due_dates[]') or (req_json.get('cheque_due_dates[]') if is_json else []) or []
            for idx in range(max(len(cheque_sayads), len(cheque_amounts))):
                sayad_val = cheque_sayads[idx].strip() if idx < len(cheque_sayads) else ''
                chk_amt = safe_int(cheque_amounts[idx], 0) if idx < len(cheque_amounts) else 0
                if sayad_val or chk_amt > 0:
                    cheques_to_create.append({
                        'sayad': sayad_val or 'ثبت در صندوق',
                        'bank': cheque_banks[idx] if idx < len(cheque_banks) and cheque_banks[idx] else 'نامشخص',
                        'amount': chk_amt,
                        'due_date': cheque_due_dates[idx] if idx < len(cheque_due_dates) and cheque_due_dates[idx] else 'نامشخص'
                    })

        chk_sum = sum(c['amount'] for c in cheques_to_create)
        if paid_cheque > 0 and not cheques_to_create:
            cheques_to_create.append({
                'sayad': str(req_json.get('sayad_number') or request.form.get('sayad_number') or 'ثبت در صندوق'),
                'bank': str(req_json.get('bank_name') or request.form.get('bank_name') or 'نامشخص'),
                'amount': paid_cheque,
                'due_date': str(req_json.get('due_shamsi_date') or request.form.get('due_shamsi_date') or now_j.strftime("%Y/%m/%d"))
            })
        elif chk_sum > 0 and paid_cheque == 0:
            paid_cheque = chk_sum

        # مانده تسویه نشده / بیعانه بر اساس پرداخت‌های واقعی وارد شده
        total_paid_immediate = paid_pos + paid_card + paid_cash
        total_received = total_paid_immediate + paid_cheque
        raw_remaining = req_json.get('remaining_balance') if is_json else request.form.get('remaining_balance')

        # قانون طلایی: نسیه غیرتحمیلی - اگر هیچ پرداختی وارد نشود مانده برابر کل مبلغ است و هرگز به پوز تحمیل نمی‌شود
        if total_received == 0:
            remaining_balance = total_amount
            is_settled = False
        elif raw_remaining is not None and str(raw_remaining).strip() != '':
            remaining_balance = safe_int(raw_remaining, 0)
            is_settled = (remaining_balance <= 0) and (paid_cheque == 0)
        else:
            if total_received < total_amount:
                remaining_balance = max(0, total_amount - total_received)
                is_settled = False
            else:
                remaining_balance = 0
                is_settled = (paid_cheque == 0)

        # تشخیص روش پرداخت برای نمایش در فاکتور
        active_methods = []
        if paid_pos > 0: active_methods.append(f"کارتخوان: {paid_pos:,}")
        if paid_card > 0: active_methods.append(f"کارت/شبا: {paid_card:,}")
        if paid_cash > 0: active_methods.append(f"نقد: {paid_cash:,}")
        if paid_cheque > 0: active_methods.append(f"چک صیادی: {paid_cheque:,}")
        if remaining_balance > 0: active_methods.append(f"مانده تسویه نشده (نسیه): {remaining_balance:,}")
        payment_method_str = " | ".join(active_methods) if active_methods else "در انتظار تسویه (نسیه)"

        dest_card = (req_json.get('dest_card_number') or request.form.get('dest_card_number', '')).strip()
        dest_sheba = (req_json.get('dest_sheba_number') or request.form.get('dest_sheba_number', '')).strip()

        partner_share_raw = req_json.get('partner_share') if is_json else request.form.get('partner_share')
        split_ratio_raw = req_json.get('split_ratio') if is_json else request.form.get('split_ratio')
        if not second_seller_id:
            split_ratio = 100
        elif partner_share_raw is not None and str(partner_share_raw).strip() != '':
            p_share = max(0, min(100, safe_int(partner_share_raw, 0)))
            split_ratio = 100 - p_share
        else:
            split_ratio = max(0, min(100, safe_int(split_ratio_raw, 100)))

        customer_rating = safe_int(req_json.get('customer_rating') or request.form.get('customer_rating'), 5)

        # دریافت تصویر فاکتور دفتری
        paper_img_file = request.files.get('paper_invoice_image') if not is_json else None
        paper_img_name = None
        if paper_img_file and paper_img_file.filename:
            paper_img_name = save_paper_invoice_file(paper_img_file)
        elif req_json.get('existing_paper_image') or request.form.get('existing_paper_image'):
            paper_img_name = (req_json.get('existing_paper_image') or request.form.get('existing_paper_image', '')).strip()

        new_inv = Invoice(
            invoice_number=invoice_number,
            customer_id=customer.id if customer else None,
            customer_name=customer_name,
            customer_phone=customer_phone,
            items_desc=req_json.get('items_desc') or request.form.get('items_desc'),
            status=status,
            proforma_valid_until=req_json.get('proforma_valid_until') or request.form.get('proforma_valid_until'),
            invoice_type=inv_type,
            return_reason=req_json.get('return_reason') or request.form.get('return_reason'),
            payment_method=payment_method_str,
            paid_pos=paid_pos,
            paid_card=paid_card,
            paid_cash=paid_cash,
            paid_cheque=paid_cheque,
            remaining_balance=remaining_balance,
            paid_amount=total_paid_immediate,
            dest_card_number=dest_card,
            dest_sheba_number=dest_sheba,
            payment_tracking_code=req_json.get('payment_tracking_code') or request.form.get('payment_tracking_code'),
            total_amount=total_amount,
            due_settlement_date=req_json.get('due_settlement_date') or request.form.get('due_settlement_date'),
            is_settled=(remaining_balance <= 0) and (paid_cheque == 0),
            paper_invoice_image=paper_img_name,
            seller_id=seller_id,
            second_seller_id=second_seller_id,
            split_ratio=split_ratio,
            customer_rating=customer_rating,
            shamsi_year=now_j.year,
            shamsi_month=now_j.month,
            shamsi_day=now_j.day,
            shamsi_date_time=exact_date_time,
            shop_id=shop_id
        )
        db.session.add(new_inv)
        db.session.flush()

        # استخراج ساختار اقلام فاکتور (JSON یا فرم چندگانه)
        items_input = []
        if is_json and 'items' in req_json and isinstance(req_json['items'], list):
            for it in req_json['items']:
                items_input.append({
                    'inventory_id': it.get('inventory_id') or it.get('item_inventory_id'),
                    'catalog_id': it.get('catalog_id') or it.get('item_catalog_id') or it.get('id'),
                    'name': (it.get('name') or it.get('custom_name') or it.get('item_custom_name') or '').strip(),
                    'category': (it.get('category') or it.get('item_category') or '').strip(),
                    'quantity': it.get('quantity') or it.get('qty') or it.get('item_quantity') or 1,
                    'unit_price': it.get('unit_price') or it.get('price') or it.get('item_unit_price') or it.get('item_price') or 0,
                    'original_price': it.get('original_price') or it.get('item_original_price') or it.get('sell_price') or 0,
                    'discount': it.get('discount') or it.get('item_discount') or 0,
                    'discount_percent': it.get('discount_percent') or it.get('item_discount_percent') or 0.0,
                    'buy_price': it.get('buy_price') or it.get('item_buy_price') or 0
                })
        else:
            def extract_parallel(key):
                if is_json:
                    val = req_json.get(key)
                    if isinstance(val, list): return val
                    if val is not None: return [val]
                    return []
                return request.form.getlist(key)

            inv_item_ids = extract_parallel('item_inventory_id[]') or extract_parallel('item_inventory_id')
            cat_item_ids = extract_parallel('item_catalog_id[]') or extract_parallel('item_catalog_id')
            custom_names = extract_parallel('item_custom_name[]') or extract_parallel('item_custom_name')
            custom_cats = extract_parallel('item_category[]') or extract_parallel('item_category')
            quantities = extract_parallel('item_quantity[]') or extract_parallel('item_quantity')
            orig_prices = extract_parallel('item_original_price[]') or extract_parallel('item_original_price')
            discount_percents = extract_parallel('item_discount_percent[]') or extract_parallel('item_discount_percent')
            discounts = extract_parallel('item_discount[]') or extract_parallel('item_discount')
            prices = extract_parallel('item_price[]') or extract_parallel('item_price') or extract_parallel('item_unit_price[]') or extract_parallel('item_unit_price')
            buy_prices = extract_parallel('item_buy_price[]') or extract_parallel('item_buy_price')

            max_len = max(len(quantities), len(prices), len(custom_names), len(inv_item_ids), len(cat_item_ids), 0)
            for idx in range(max_len):
                items_input.append({
                    'inventory_id': inv_item_ids[idx] if idx < len(inv_item_ids) else None,
                    'catalog_id': cat_item_ids[idx] if idx < len(cat_item_ids) else None,
                    'name': custom_names[idx].strip() if idx < len(custom_names) and custom_names[idx] else '',
                    'category': custom_cats[idx].strip() if idx < len(custom_cats) and custom_cats[idx] else '',
                    'quantity': quantities[idx] if idx < len(quantities) else 1,
                    'unit_price': prices[idx] if idx < len(prices) else 0,
                    'original_price': orig_prices[idx] if idx < len(orig_prices) else 0,
                    'discount': discounts[idx] if idx < len(discounts) else 0,
                    'discount_percent': discount_percents[idx] if idx < len(discount_percents) else 0.0,
                    'buy_price': buy_prices[idx] if idx < len(buy_prices) else 0
                })

        total_actual_buy_cost = 0
        categories_used = set()
        items_total_sum = 0
        items_gross_sum = 0
        items_discount_sum = 0
        has_any_custom = False
        created_invoice_items = []
        auto_learned_names = set()

        for item_data in items_input:
            qty = safe_int(item_data.get('quantity'), 1)
            if qty <= 0:
                qty = 1
            orig_p = safe_int(item_data.get('original_price'), 0)
            final_p = safe_int(item_data.get('unit_price'), 0)
            disc_pct = safe_float(item_data.get('discount_percent'), 0.0)
            disc_val = safe_int(item_data.get('discount'), 0)
            custom_buy_p = safe_int(item_data.get('buy_price'), 0)

            item_id_val = safe_int(item_data.get('inventory_id'), None)
            cat_id_val = safe_int(item_data.get('catalog_id'), None)
            name_val = item_data.get('name', '').strip()

            inv_item = InventoryItem.query.get(item_id_val) if item_id_val else None
            cat_obj = ProductCatalog.query.get(cat_id_val) if cat_id_val else None

            # آیا کاربر صراحتاً یک کالای انبار یا کاتالوگ انتخاب کرده؟ (برای تشخیص سفارشی بودن)
            user_explicitly_linked_inventory = (inv_item is not None) or (cat_obj is not None)

            # اگر از کاتالوگ انتخاب شده اما در انبار این شعبه رکورد ندارد، برای ردیابی انبار ایجاد کنیم
            if cat_obj and not inv_item:
                inv_item = InventoryItem.query.filter_by(name=cat_obj.name, shop_id=shop_id).first()
                if not inv_item:
                    inv_item = InventoryItem(
                        name=cat_obj.name,
                        category=cat_obj.category,
                        brand=cat_obj.brand,
                        code=cat_obj.code,
                        sell_price=cat_obj.sell_price,
                        buy_price=cat_obj.buy_price or 0,
                        stock_quantity=0,
                        shop_id=shop_id
                    )
                    db.session.add(inv_item)
                    db.session.flush()

            if inv_item and not name_val:
                name_val = inv_item.name
            elif cat_obj and not name_val:
                name_val = cat_obj.name

            if not name_val:
                if final_p <= 0 and orig_p <= 0 and not inv_item:
                    continue
                name_val = 'تجهیزات بهداشتی'

            # تعیین قیمت پایه مصوب و قیمت نهایی
            if orig_p <= 0:
                if inv_item and inv_item.sell_price > 0:
                    orig_p = inv_item.sell_price
                elif cat_obj and cat_obj.sell_price > 0:
                    orig_p = cat_obj.sell_price
                elif final_p > 0:
                    orig_p = final_p

            if final_p <= 0:
                if orig_p > 0:
                    if disc_pct > 0:
                        final_p = int(orig_p * (1 - (disc_pct / 100.0)))
                    elif disc_val > 0:
                        final_p = max(0, orig_p - disc_val)
                    else:
                        final_p = orig_p
                else:
                    final_p = 0

            if orig_p < final_p:
                orig_p = final_p

            row_discount = max(0, (orig_p - final_p) * qty) if orig_p > final_p else (disc_val * qty if disc_val > 0 else 0)
            row_total = final_p * qty
            row_gross = orig_p * qty

            items_gross_sum += row_gross
            items_discount_sum += row_discount
            items_total_sum += row_total

            # اگر شناسه کالا ارسال نشده بود، بررسی تطابق خودکار نام کالا با انبار همین شعبه
            # (فقط برای کسر موجودی - تأثیری روی is_custom_row ندارد)
            if not inv_item and name_val:
                inv_item = InventoryItem.query.filter_by(name=name_val, shop_id=shop_id).first()

            cat_val = inv_item.category if inv_item else (cat_obj.category if cat_obj else (item_data.get('category') or 'عمومی'))
            if cat_val:
                categories_used.add(cat_val)

            if cat_val and not Category.query.filter_by(name=cat_val).first():
                db.session.add(Category(name=cat_val))
                db.session.flush()

            # بررسی تطابق با کاتالوگ
            cat_match = None
            if not user_explicitly_linked_inventory:
                cat_match = ProductCatalog.query.filter(ProductCatalog.name == name_val).first()
                if not cat_match and len(name_val) >= 5:
                    cat_match = ProductCatalog.query.filter(ProductCatalog.name.contains(name_val[:10])).first()

            # استخراج بهای خرید واقعی و تشخیص اقلام سفارشی
            # «سفارشی» = هر کالایی که کاربر صراحتاً از انبار یا کاتالوگ انتخاب نکرده باشد
            is_custom_row = not user_explicitly_linked_inventory
            buy_p = 0
            if custom_buy_p > 0:
                buy_p = custom_buy_p
            elif user_explicitly_linked_inventory and inv_item and inv_item.buy_price > 0:
                buy_p = inv_item.buy_price
            elif user_explicitly_linked_inventory and cat_obj and cat_obj.buy_price > 0:
                buy_p = cat_obj.buy_price
            else:
                buy_p = 0

            if is_custom_row:
                has_any_custom = True

            # خودآموزی کاتالوگ برای اقلام سفارشی جدید
            if is_custom_row and name_val and name_val != 'تجهیزات بهداشتی' and not inv_item:
                if name_val not in auto_learned_names:
                    existing_cat = ProductCatalog.query.filter(ProductCatalog.name == name_val).first()
                    if not existing_cat:
                        catalog_sell_p = orig_p if orig_p > 0 else final_p
                        new_cat_entry = ProductCatalog(
                            name=name_val,
                            category=cat_val or 'عمومی',
                            brand='سفارشی',
                            buy_price=buy_p,
                            sell_price=catalog_sell_p,
                            description="ثبت خودکار از فاکتور فروش (اقلام خارج از لیست)"
                        )
                        db.session.add(new_cat_entry)
                        db.session.flush()
                        auto_learned_names.add(name_val)

            row_profit = row_total - (buy_p * qty)
            total_actual_buy_cost += (buy_p * qty)

            inv_row = InvoiceItem(
                invoice_id=new_inv.id,
                inventory_item_id=inv_item.id if inv_item else None,
                item_name=name_val,
                category=cat_val,
                quantity=qty,
                unit_buy_price=buy_p,
                unit_sell_price=orig_p,
                discount=row_discount,
                total_price=row_total,
                row_profit=row_profit,
                is_custom=is_custom_row
            )
            db.session.add(inv_row)
            created_invoice_items.append(inv_row)

            # کسر اتمیک از انبار شعبه هدف برای فاکتور قطعی و ثبت لاگ انبار
            if status == 'final' and inv_item:
                if inv_type == 'sale':
                    record_stock_change(inv_item.id, shop_id, 'sale', -qty, new_inv.invoice_number, session.get('full_name'), f"فروش در فاکتور {new_inv.invoice_number}", commit=False)
                elif inv_type == 'return':
                    record_stock_change(inv_item.id, shop_id, 'return', qty, new_inv.invoice_number, session.get('full_name'), f"مرجوعی فاکتور {new_inv.invoice_number}", commit=False)

        # اگر اقلام بدون قیمت بودند اما مبلغ کل فاکتور دستی وارد شده است
        if new_inv.total_amount > 0 and items_total_sum <= 0:
            if created_invoice_items:
                num_items = len(created_invoice_items)
                per_item = new_inv.total_amount // num_items
                remainder = new_inv.total_amount % num_items
                total_actual_buy_cost = 0
                for i, row in enumerate(created_invoice_items):
                    row_tot = per_item + (remainder if i == 0 else 0)
                    row.total_price = row_tot
                    row.unit_sell_price = int(row_tot / max(1, row.quantity))
                    row.discount = 0
                    if row.unit_buy_price <= 0:
                        row.unit_buy_price = 0
                    row.row_profit = row.total_price - (row.unit_buy_price * row.quantity)
                    total_actual_buy_cost += (row.unit_buy_price * row.quantity)
                items_gross_sum = new_inv.total_amount
                items_total_sum = new_inv.total_amount
            else:
                fallback_row = InvoiceItem(
                    invoice_id=new_inv.id,
                    item_name='تجهیزات بهداشتی و ساختمانی',
                    category='عمومی',
                    quantity=1,
                    unit_buy_price=0,
                    unit_sell_price=new_inv.total_amount,
                    discount=0,
                    total_price=new_inv.total_amount,
                    row_profit=new_inv.total_amount,
                    is_custom=True
                )
                db.session.add(fallback_row)
                created_invoice_items.append(fallback_row)
                categories_used.add('عمومی')
                total_actual_buy_cost = 0
                items_gross_sum = new_inv.total_amount
                items_total_sum = new_inv.total_amount

        # اگر مبلغ کل فاکتور در هدر وارد نشده بود اما اقلام قیمت داشتند
        if new_inv.total_amount <= 0 and items_total_sum > 0:
            new_inv.total_amount = items_total_sum
            total_amount = items_total_sum
            # رعایت عدم تحمیل نسیه: اگر پرداختی نیست مانده برابر کل مبلغ است
            if total_received == 0:
                remaining_balance = total_amount
                new_inv.remaining_balance = remaining_balance
                new_inv.is_settled = False
            elif remaining_balance == 0 and total_received < total_amount:
                remaining_balance = max(0, total_amount - total_received)
                new_inv.remaining_balance = remaining_balance
                new_inv.is_settled = False
            else:
                new_inv.remaining_balance = remaining_balance
                new_inv.is_settled = (remaining_balance <= 0) and (paid_cheque == 0)

        # تنظیم مبالغ ناخالص و تخفیف کل فاکتور
        new_inv.subtotal_amount = max(items_gross_sum, new_inv.total_amount) if items_gross_sum > 0 else new_inv.total_amount
        if new_inv.total_amount > 0 and items_gross_sum > new_inv.total_amount:
            new_inv.discount_amount = max(items_discount_sum, items_gross_sum - new_inv.total_amount)
        else:
            new_inv.discount_amount = items_discount_sum

        # اعتبارسنجی نهایی مبلغ فاکتور
        if new_inv.total_amount <= 0:
            db.session.rollback()
            if is_json:
                return jsonify({'success': False, 'error': 'مبلغ کل فاکتور نمی‌تواند صفر یا خالی باشد. لطفاً اقلام یا مبلغ فاکتور را وارد فرمایید.'}), 400
            flash('مبلغ کل فاکتور نمی‌تواند صفر یا خالی باشد. لطفاً اقلام یا مبلغ فاکتور را وارد فرمایید.', 'warning')
            return redirect(request.referrer or url_for('seller_dashboard'))

        new_inv.categories_json = json.dumps(list(categories_used), ensure_ascii=False)
        new_inv.actual_buy_cost = total_actual_buy_cost
        new_inv.real_profit = new_inv.total_amount - new_inv.actual_buy_cost
        new_inv.has_custom_items = has_any_custom

        # ممیزی هوشمند آنی فاکتور توسط هوش مصنوعی
        audit_warnings = []
        if new_inv.invoice_type == 'sale' and new_inv.status == 'final':
            if new_inv.actual_buy_cost > 0 and new_inv.real_profit < 0:
                audit_warnings.append(f"فروش با زیان: مبلغ فاکتور ({new_inv.total_amount:,}) کمتر از بهای تمام‌شده ({new_inv.actual_buy_cost:,}) است.")
            if new_inv.subtotal_amount > 1000000 and (new_inv.discount_amount or 0) > (new_inv.subtotal_amount * 0.25):
                disc_p = round(((new_inv.discount_amount or 0) / new_inv.subtotal_amount) * 100, 1)
                audit_warnings.append(f"تخفیف بالا: {disc_p}٪ تخفیف اعمال شده است.")
        if audit_warnings:
            new_inv.ai_audit_flags = " | ".join(audit_warnings)

        # ثبت چک‌های صیادی ایجاد شده
        for chk_data in cheques_to_create:
            chk = Cheque(
                invoice_id=new_inv.id,
                sayad_number=chk_data['sayad'],
                bank_name=chk_data['bank'],
                customer_name=new_inv.customer_name,
                customer_phone=new_inv.customer_phone,
                amount=chk_data['amount'],
                due_shamsi_date=chk_data['due_date'],
                shop_id=shop_id,
                status='pending'
            )
            db.session.add(chk)

        # ثبت در CRM مشتری
        if customer:
            if inv_type == 'sale':
                customer.total_purchases += new_inv.total_amount
                if new_inv.remaining_balance > 0:
                    customer.outstanding_balance += new_inv.remaining_balance
            elif inv_type == 'return':
                customer.total_purchases = max(0, customer.total_purchases - new_inv.total_amount)
                if new_inv.remaining_balance > 0:
                    customer.outstanding_balance = max(0, customer.outstanding_balance - new_inv.remaining_balance)
            try:
                ai_customer_credit_risk(customer.id)
            except Exception:
                pass

        db.session.commit()
        
        # ارسال خودکار پیامک گارانتی و لینک فاکتور به مشتری (در صورت فاکتور فروش قطعی)
        if new_inv.status == 'final' and new_inv.invoice_type == 'sale' and new_inv.customer_phone:
            try:
                sms_success, sms_msg = send_invoice_sms(new_inv)
                if sms_success:
                    flash('پیامک گارانتی و لینک فاکتور با موفقیت به خریدار ارسال شد.', 'info')
                else:
                    app.logger.info(f"SMS auto-send notice: {sms_msg}")
            except Exception as ex:
                app.logger.warning(f"SMS auto-trigger exception: {ex}")

        log_activity(f"ثبت سند {new_inv.invoice_number} ({status}) به مبلغ {total_amount:,} تومان با پرداخت ترکیبی", session.get('full_name'), "فروش")
        
        if is_json:
            return jsonify({
                'success': True,
                'invoice_id': new_inv.id,
                'invoice_number': new_inv.invoice_number,
                'total_amount': new_inv.total_amount,
                'remaining_balance': new_inv.remaining_balance,
                'paid_amount': new_inv.paid_amount,
                'is_settled': new_inv.is_settled
            })

        flash(f'فاکتور {new_inv.invoice_number} با موفقیت در سامانه ثبت شد و تغییرات انبار و حسابداری اعمال گردید.', 'success')
        return redirect(url_for('seller_dashboard'))

    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error creating invoice: {e}", exc_info=True)
        if is_json:
            return jsonify({'success': False, 'error': str(e)}), 400
        flash(f'خطا در ثبت فاکتور: {str(e)}', 'error')
        return redirect(request.referrer or url_for('seller_dashboard'))


@pos_bp.route('/invoice/convert/<int:invoice_id>', methods=['POST'])
def convert_proforma(invoice_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    inv = Invoice.query.get_or_404(invoice_id)
    inv.status = 'final'
    
    # کسر اقلام از انبار در لحظه قطعی شدن (اتمیک)
    for row in inv.items:
        if row.inventory_item_id:
            record_stock_change(row.inventory_item_id, inv.shop_id, 'sale', -row.quantity, inv.invoice_number, session.get('full_name'), f"تبدیل پیش‌فاکتور به قطعی {inv.invoice_number}", commit=False)

    db.session.commit()

    # ارسال خودکار پیامک گارانتی پس از قطعی شدن پیش‌فاکتور
    if inv.invoice_type == 'sale' and inv.customer_phone:
        try:
            sms_success, sms_msg = send_invoice_sms(inv)
            if sms_success:
                flash('پیامک گارانتی و لینک فاکتور برای خریدار ارسال گردید.', 'info')
        except Exception as ex:
            app.logger.warning(f"SMS trigger error: {ex}")
    log_activity(f"تبدیل پیش‌فاکتور {inv.invoice_number} به فاکتور قطعی و کسر انبار", session.get('full_name'), "فروش")
    flash(f'پیش‌فاکتور {inv.invoice_number} به فاکتور قطعی تبدیل و از انبار کسر شد.', 'success')
    return redirect(url_for('seller_dashboard'))


@pos_bp.route('/invoice/settle_deposit/<int:invoice_id>', methods=['POST'])
@pos_bp.route('/settle_deposit/<int:invoice_id>', methods=['POST'])
def settle_deposit(invoice_id):
    """تسویه مانده فاکتور - جزئی یا کامل - با ثبت روش پرداخت"""
    if 'user_id' not in session:
        return redirect(url_for('login'))
    inv = Invoice.query.get_or_404(invoice_id)
    user = User.query.get(session['user_id'])

    # بررسی دسترسی: ادمین یا فروشنده ثبت‌کننده
    if user.role != 'admin' and inv.seller_id != user.id and inv.second_seller_id != user.id:
        flash('شما دسترسی تسویه این فاکتور را ندارید.', 'error')
        return redirect(url_for('seller_dashboard'))

    # دریافت مبلغ تسویه از فرم (پیش‌فرض: کل مانده)
    settle_amount = safe_int(request.form.get('settle_amount'), inv.remaining_balance or 0)
    settle_method = request.form.get('settle_method', 'pos')  # روش پرداخت تسویه

    if settle_amount <= 0:
        flash('مبلغ تسویه باید بیشتر از صفر باشد.', 'error')
        return redirect(url_for('seller_dashboard'))

    old_remaining = inv.remaining_balance or 0
    actual_settle = min(settle_amount, old_remaining)  # نمی‌توان بیشتر از مانده تسویه کرد

    # آپدیت فیلدهای پرداخت بر اساس روش
    if settle_method == 'pos':
        inv.paid_pos = (inv.paid_pos or 0) + actual_settle
    elif settle_method == 'card':
        inv.paid_card = (inv.paid_card or 0) + actual_settle
    elif settle_method == 'cash':
        inv.paid_cash = (inv.paid_cash or 0) + actual_settle

    inv.paid_amount = (inv.paid_amount or 0) + actual_settle
    inv.remaining_balance = max(old_remaining - actual_settle, 0)
    inv.is_settled = (inv.remaining_balance <= 0)

    # آپدیت روش پرداخت در متن فاکتور
    method_names = {'pos': 'کارتخوان', 'card': 'کارت‌به‌کارت', 'cash': 'نقد'}
    settle_note = f" | تسویه {actual_settle:,} ({method_names.get(settle_method, 'نامشخص')})"
    inv.payment_method = (inv.payment_method or '') + settle_note

    # آپدیت حساب مشتری در CRM
    if inv.customer_id:
        from models import Customer
        cust = Customer.query.get(inv.customer_id)
        if cust and cust.outstanding_balance > 0:
            cust.outstanding_balance = max(cust.outstanding_balance - actual_settle, 0)

    db.session.commit()

    status_msg = 'کامل' if inv.is_settled else f'جزئی ({inv.remaining_balance:,} تومان مانده)'
    log_activity(
        f"تسویه {status_msg} مانده فاکتور {inv.invoice_number} به مبلغ {actual_settle:,} تومان ({method_names.get(settle_method,'')})",
        session.get('full_name'), "فروش"
    )
    flash(f'مبلغ {actual_settle:,} تومان از مانده فاکتور {inv.invoice_number} تسویه شد. {"✅ کاملاً تسویه شد." if inv.is_settled else f"⏳ مانده باقی: {inv.remaining_balance:,} تومان"}', 'success')
    if user.role == 'admin':
        return redirect(request.referrer or url_for('admin_dashboard'))
    return redirect(request.referrer or url_for('seller_dashboard'))


@pos_bp.route('/api/invoice/check_number', methods=['GET'])
def api_check_invoice_number():
    """استعلام آنی شماره فاکتور جهت جلوگیری از تداخل و شناسایی دقیق ثبت‌کننده"""
    if 'user_id' not in session:
        return jsonify({'exists': False, 'error': 'unauthorized'}), 401
    
    num = (request.args.get('num') or request.args.get('invoice_number') or '').strip()
    exclude_id = safe_int(request.args.get('exclude_id'), None)

    if not num:
        return jsonify({'exists': False})

    query = Invoice.query.filter_by(invoice_number=num)
    if exclude_id:
        query = query.filter(Invoice.id != exclude_id)
    
    existing_inv = query.first()
    if not existing_inv:
        return jsonify({'exists': False})

    seller_name = existing_inv.seller.full_name if existing_inv.seller else 'نامشخص'
    shop_name = existing_inv.shop.name if existing_inv.shop else f'شعبه {existing_inv.shop_id}'

    return jsonify({
        'exists': True,
        'invoice_id': existing_inv.id,
        'invoice_number': existing_inv.invoice_number,
        'seller_id': existing_inv.seller_id,
        'seller_name': seller_name,
        'shop_id': existing_inv.shop_id,
        'shop_name': shop_name,
        'customer_name': existing_inv.customer_name,
        'total_amount': existing_inv.total_amount,
        'shamsi_date_time': existing_inv.shamsi_date_time,
        'status': existing_inv.status,
        'invoice_type': existing_inv.invoice_type
    })


@pos_bp.route('/invoice/edit/<int:invoice_id>', methods=['GET', 'POST'])
def edit_invoice(invoice_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    inv = Invoice.query.get_or_404(invoice_id)
    user = User.query.get(session['user_id'])
    
    # بررسی دسترسی: ادمین یا فروشنده ثبت‌کننده یا همکار
    if user.role != 'admin' and inv.seller_id != user.id and inv.second_seller_id != user.id:
        flash('شما دسترسی ویرایش این فاکتور را ندارید.', 'error')
        return redirect(url_for('seller_dashboard'))
        
    if request.method == 'GET':
        colleagues = User.query.filter(User.id != user.id, User.is_active == True).all()
        inventory_items = InventoryItem.query.filter_by(shop_id=inv.shop_id).all()
        catalog_products = ProductCatalog.query.order_by(ProductCatalog.name).limit(35).all()
        all_categories = Category.query.all()
        bank_accounts = BankAccount.query.filter_by(is_active=True).all()
        return render_template(
            'edit_invoice.html',
            invoice=inv,
            user=user,
            colleagues=colleagues,
            inventory_items=inventory_items,
            catalog_products=catalog_products,
            all_categories=all_categories,
            bank_accounts=bank_accounts,
            return_reasons=RETURN_REASONS
        )
        
    # POST: ذخیره تغییرات
    try:
        old_inv_number = inv.invoice_number
        new_inv_number = request.form.get('invoice_number', '').strip()

        # بررسی و اعتبارسنجی شماره فاکتور جدید در صورت تغییر یا ارسال
        if new_inv_number and new_inv_number != old_inv_number:
            collision_inv = Invoice.query.filter(Invoice.invoice_number == new_inv_number, Invoice.id != inv.id).first()
            if collision_inv:
                seller_name = collision_inv.seller.full_name if collision_inv.seller else 'نامشخص'
                shop_name = collision_inv.shop.name if collision_inv.shop else f'شعبه {collision_inv.shop_id}'
                flash(f'شماره فاکتور «{new_inv_number}» قبلاً توسط {seller_name} در {shop_name} (تاریخ {collision_inv.shamsi_date_time}) ثبت شده است! لطفاً شماره دیگری انتخاب فرمایید.', 'warning')
                return redirect(request.referrer or url_for('edit_invoice', invoice_id=inv.id))
            inv.invoice_number = new_inv_number

        old_total = inv.total_amount
        old_remaining = inv.remaining_balance
        old_status = inv.status
        old_inv_type = inv.invoice_type
        
        # ۱. بازگرداندن تغییرات انبار فاکتور قبلی (در صورت قطعی بودن)
        if old_status == 'final':
            for row in inv.items:
                if row.inventory_item_id:
                    if old_inv_type == 'sale':
                        record_stock_change(row.inventory_item_id, inv.shop_id, 'adjustment', row.quantity, inv.invoice_number, session.get('full_name'), f"اصلاح موجودی انبار جهت ویرایش فاکتور {inv.invoice_number}", commit=False)
                    elif old_inv_type == 'return':
                        record_stock_change(row.inventory_item_id, inv.shop_id, 'adjustment', -row.quantity, inv.invoice_number, session.get('full_name'), f"اصلاح موجودی انبار جهت ویرایش مرجوعی {inv.invoice_number}", commit=False)

        # ۲. اصلاح حساب مشتری قبلی
        if inv.customer:
            if old_inv_type == 'sale':
                inv.customer.total_purchases = max(0, inv.customer.total_purchases - old_total)
                inv.customer.outstanding_balance = max(0, inv.customer.outstanding_balance - old_remaining)
            elif old_inv_type == 'return':
                inv.customer.total_purchases += old_total
                inv.customer.outstanding_balance += old_remaining

        # ۳. دریافت مقادیر جدید
        customer_name = request.form.get('customer_name', '').strip() or 'مشتری حضوری'
        customer_phone = request.form.get('customer_phone', '').strip()
        customer = get_or_create_customer(customer_name, customer_phone, shop_id=inv.shop_id) if (customer_phone or customer_name) else None

        paid_pos = safe_int(request.form.get('paid_pos'), 0)
        paid_card = safe_int(request.form.get('paid_card'), 0)
        paid_cash = safe_int(request.form.get('paid_cash'), 0)

        sayad_list = request.form.getlist('cheque_sayad[]')
        bank_list = request.form.getlist('cheque_bank[]')
        amount_list = request.form.getlist('cheque_amount[]')
        due_list = request.form.getlist('cheque_due_date[]')

        paid_cheque = 0
        cheques_to_create = []
        for c_idx in range(len(sayad_list)):
            c_sayad = sayad_list[c_idx].strip() if c_idx < len(sayad_list) else ''
            c_bank = bank_list[c_idx].strip() if c_idx < len(bank_list) else 'نامشخص'
            c_amt = safe_int(amount_list[c_idx], 0) if c_idx < len(amount_list) else 0
            c_due = due_list[c_idx].strip() if c_idx < len(due_list) else ''
            
            if c_amt > 0:
                paid_cheque += c_amt
                cheques_to_create.append({
                    'sayad': c_sayad,
                    'bank': c_bank,
                    'amount': c_amt,
                    'due_date': c_due
                })

        total_amount = safe_int(request.form.get('total_amount'), 0)
        
        total_paid_immediate = paid_pos + paid_card + paid_cash
        total_covered = total_paid_immediate + paid_cheque
        remaining_balance = max(0, total_amount - total_covered)

        method_parts = []
        if paid_pos > 0:
            method_parts.append(f"کارتخوان: {paid_pos:,}")
        if paid_card > 0:
            method_parts.append(f"کارت/شبا: {paid_card:,}")
        if paid_cash > 0:
            method_parts.append(f"نقد: {paid_cash:,}")
        if paid_cheque > 0:
            method_parts.append(f"{len(cheques_to_create)} فقره چک: {paid_cheque:,}")
        if remaining_balance > 0:
            method_parts.append(f"مانده نسیه: {remaining_balance:,}")

        payment_method_str = " | ".join(method_parts) if method_parts else "تسویه کامل"

        status = request.form.get('status', 'final')
        inv_type = request.form.get('invoice_type', 'sale')
        second_seller_id = request.form.get('second_seller_id')
        second_seller_id = safe_int(second_seller_id, None) if second_seller_id and second_seller_id != 'none' else None

        # بروزرسانی مقادیر هدر فاکتور
        inv.customer_id = customer.id if customer else None
        inv.customer_name = customer_name
        inv.customer_phone = customer_phone
        inv.items_desc = request.form.get('items_desc')
        inv.status = status
        inv.proforma_valid_until = request.form.get('proforma_valid_until')
        inv.invoice_type = inv_type
        inv.return_reason = request.form.get('return_reason')
        inv.payment_method = payment_method_str
        inv.paid_pos = paid_pos
        inv.paid_card = paid_card
        inv.paid_cash = paid_cash
        inv.paid_cheque = paid_cheque
        inv.remaining_balance = remaining_balance
        inv.paid_amount = total_paid_immediate
        inv.dest_card_number = request.form.get('dest_card_number', '').strip()
        inv.dest_sheba_number = request.form.get('dest_sheba_number', '').strip()
        inv.payment_tracking_code = request.form.get('payment_tracking_code')
        inv.total_amount = total_amount
        inv.due_settlement_date = request.form.get('due_settlement_date')
        inv.is_settled = (remaining_balance <= 0)

        # تصویر فاکتور دفتری
        new_paper_img = request.files.get('paper_invoice_image')
        if new_paper_img and new_paper_img.filename:
            inv.paper_invoice_image = save_paper_invoice_file(new_paper_img)
        elif request.form.get('remove_paper_image') == '1':
            inv.paper_invoice_image = None
        elif request.form.get('existing_paper_image'):
            inv.paper_invoice_image = request.form.get('existing_paper_image').strip()

        inv.second_seller_id = second_seller_id
        partner_share_raw = request.form.get('partner_share')
        split_ratio_raw = request.form.get('split_ratio')
        if not second_seller_id:
            inv.second_seller_id = None
            inv.split_ratio = 100
        elif partner_share_raw is not None and str(partner_share_raw).strip() != '':
            p_share = max(0, min(100, safe_int(partner_share_raw, 0)))
            inv.split_ratio = 100 - p_share
        else:
            inv.split_ratio = max(0, min(100, safe_int(split_ratio_raw, 100)))

        inv.customer_rating = safe_int(request.form.get('customer_rating'), 5)

        # ۴. پاکسازی اقلام و چک‌های قبلی
        InvoiceItem.query.filter_by(invoice_id=inv.id).delete()
        Cheque.query.filter_by(invoice_id=inv.id).delete()

        # ۵. ایجاد اقلام جدید و کسر از انبار
        inv_item_ids = request.form.getlist('item_inventory_id[]')
        custom_names = request.form.getlist('item_custom_name[]')
        custom_cats = request.form.getlist('item_category[]')
        quantities = request.form.getlist('item_quantity[]')
        orig_prices = request.form.getlist('item_original_price[]')
        discount_percents = request.form.getlist('item_discount_percent[]')
        prices = request.form.getlist('item_price[]')
        buy_prices = request.form.getlist('item_buy_price[]')

        total_actual_buy_cost = 0
        categories_used = set()
        items_total_sum = 0
        items_gross_sum = 0
        items_discount_sum = 0
        has_any_custom = False
        created_invoice_items = []
        auto_learned_names = set()

        for idx in range(len(quantities)):
            qty = safe_int(quantities[idx], 1) if idx < len(quantities) else 1
            if qty <= 0:
                qty = 1
            orig_p = safe_int(orig_prices[idx], 0) if idx < len(orig_prices) else 0
            final_p = safe_int(prices[idx], 0) if idx < len(prices) else 0
            disc_pct = safe_float(discount_percents[idx], 0.0) if idx < len(discount_percents) else 0.0
            custom_buy_p = safe_int(buy_prices[idx], 0) if idx < len(buy_prices) else 0
            
            item_id_val = safe_int(inv_item_ids[idx], None) if idx < len(inv_item_ids) and inv_item_ids[idx] else None
            inv_item = InventoryItem.query.get(item_id_val) if item_id_val else None
            # آیا کاربر صراحتاً یک کالای انبار انتخاب کرده؟ (برای تشخیص سفارشی بودن)
            user_explicitly_linked_inventory = inv_item is not None

            name_val = inv_item.name if inv_item else (custom_names[idx].strip() if idx < len(custom_names) and custom_names[idx].strip() else '')
            if not name_val:
                if final_p <= 0 and orig_p <= 0 and not inv_item:
                    continue
                name_val = 'تجهیزات بهداشتی'

            # اگر قیمت مصوب وارد نشده بود اما کالا در انبار یا کاتالوگ قیمت داشت
            if orig_p <= 0:
                if inv_item and inv_item.sell_price > 0:
                    orig_p = inv_item.sell_price
                elif final_p > 0:
                    orig_p = final_p
            
            # اگر قیمت نهایی وارد نشده بود
            if final_p <= 0:
                if orig_p > 0:
                    if disc_pct > 0:
                        final_p = int(orig_p * (1 - (disc_pct / 100.0)))
                    else:
                        final_p = orig_p
                else:
                    final_p = 0

            # در صورت ورود تک‌قیمت یا بیشتر بودن قیمت نهایی، قیمت مصوب با نهایی هم‌تراز می‌شود
            if orig_p < final_p:
                orig_p = final_p

            # محاسبه تخفیف ردیف
            row_discount = max(0, (orig_p - final_p) * qty) if orig_p > final_p else 0
            row_total = final_p * qty
            row_gross = orig_p * qty

            items_gross_sum += row_gross
            items_discount_sum += row_discount
            items_total_sum += row_total

            # اگر شناسه کالا ارسال نشده بود، بررسی تطابق خودکار نام کالا با انبار همین شعبه
            # (فقط برای کسر موجودی - تأثیری روی is_custom_row ندارد)
            if not inv_item and name_val:
                inv_item = InventoryItem.query.filter_by(name=name_val, shop_id=inv.shop_id).first()

            cat_val = inv_item.category if inv_item else (custom_cats[idx].strip() if idx < len(custom_cats) and custom_cats[idx].strip() else 'عمومی')
            if cat_val:
                categories_used.add(cat_val)
            
            if cat_val and not Category.query.filter_by(name=cat_val).first():
                db.session.add(Category(name=cat_val))
                db.session.flush()

            # بررسی تطابق با کاتالوگ
            cat_match = None
            if not user_explicitly_linked_inventory:
                cat_match = ProductCatalog.query.filter(ProductCatalog.name == name_val).first()
                if not cat_match and len(name_val) >= 5:
                    cat_match = ProductCatalog.query.filter(ProductCatalog.name.contains(name_val[:10])).first()

            # استخراج بهای خرید واقعی و تشخیص اقلام سفارشی
            # «سفارشی» = هر کالایی که کاربر صراحتاً از انبار انتخاب نکرده باشد
            is_custom_row = not user_explicitly_linked_inventory
            buy_p = 0
            if custom_buy_p > 0:
                # فروشنده/مدیر صراحتاً قیمت خرید وارد کرده
                buy_p = custom_buy_p
            elif user_explicitly_linked_inventory and inv_item and inv_item.buy_price > 0:
                # کالای انبار با قیمت خرید مشخص
                buy_p = inv_item.buy_price
            else:
                # بهای خرید مشخص نیست → صفر منظور می‌شود (بدون پیش‌فرض تخمینی)
                buy_p = 0

            if is_custom_row:
                has_any_custom = True

            # خودآموزی کاتالوگ: ثبت خودکار کالا در ProductCatalog برای اقلام جدید/سفارشی
            if is_custom_row and name_val and name_val != 'تجهیزات بهداشتی' and not inv_item:
                if name_val not in auto_learned_names:
                    existing_cat = ProductCatalog.query.filter(ProductCatalog.name == name_val).first()
                    if not existing_cat:
                        catalog_sell_p = orig_p if orig_p > 0 else final_p
                        new_cat_entry = ProductCatalog(
                            name=name_val,
                            category=cat_val or 'عمومی',
                            brand='سفارشی',
                            buy_price=buy_p,
                            sell_price=catalog_sell_p,
                            description="ثبت خودکار از فاکتور فروش (اقلام خارج از لیست)"
                        )
                        db.session.add(new_cat_entry)
                        db.session.flush()
                        auto_learned_names.add(name_val)

            row_profit = row_total - (buy_p * qty)
            total_actual_buy_cost += (buy_p * qty)

            inv_row = InvoiceItem(
                invoice_id=inv.id,
                inventory_item_id=inv_item.id if inv_item else None,
                item_name=name_val,
                category=cat_val,
                quantity=qty,
                unit_buy_price=buy_p,
                unit_sell_price=orig_p,
                discount=row_discount,
                total_price=row_total,
                row_profit=row_profit,
                is_custom=is_custom_row
            )
            db.session.add(inv_row)
            created_invoice_items.append(inv_row)

            if status == 'final' and inv_item:
                if inv_type == 'sale':
                    record_stock_change(inv_item.id, inv.shop_id, 'sale', -qty, inv.invoice_number, session.get('full_name'), f"فروش پس از ویرایش فاکتور {inv.invoice_number}", commit=False)
                elif inv_type == 'return':
                    record_stock_change(inv_item.id, inv.shop_id, 'return', qty, inv.invoice_number, session.get('full_name'), f"مرجوعی پس از ویرایش فاکتور {inv.invoice_number}", commit=False)

        # اگر اقلام بدون قیمت بودند اما مبلغ کل فاکتور دستی وارد شده است
        if inv.total_amount > 0 and items_total_sum <= 0:
            if created_invoice_items:
                num_items = len(created_invoice_items)
                per_item = inv.total_amount // num_items
                remainder = inv.total_amount % num_items
                total_actual_buy_cost = 0
                for i, row in enumerate(created_invoice_items):
                    row_tot = per_item + (remainder if i == 0 else 0)
                    row.total_price = row_tot
                    row.unit_sell_price = int(row_tot / max(1, row.quantity))
                    row.discount = 0
                    if row.unit_buy_price <= 0:
                        row.unit_buy_price = 0
                    row.row_profit = row.total_price - (row.unit_buy_price * row.quantity)
                    total_actual_buy_cost += (row.unit_buy_price * row.quantity)
                items_gross_sum = inv.total_amount
                items_total_sum = inv.total_amount
            else:
                fallback_row = InvoiceItem(
                    invoice_id=inv.id,
                    item_name='تجهیزات بهداشتی و ساختمانی',
                    category='عمومی',
                    quantity=1,
                    unit_buy_price=0,
                    unit_sell_price=inv.total_amount,
                    discount=0,
                    total_price=inv.total_amount,
                    row_profit=inv.total_amount,
                    is_custom=True
                )
                db.session.add(fallback_row)
                created_invoice_items.append(fallback_row)
                categories_used.add('عمومی')
                total_actual_buy_cost = 0
                items_gross_sum = inv.total_amount
                items_total_sum = inv.total_amount

        if inv.total_amount <= 0 and items_total_sum > 0:
            inv.total_amount = items_total_sum
            total_amount = items_total_sum
            remaining_balance = max(0, total_amount - total_covered)
            inv.remaining_balance = remaining_balance
            inv.is_settled = (remaining_balance <= 0)

        # تنظیم مبالغ ناخالص و تخفیف کل فاکتور
        inv.subtotal_amount = max(items_gross_sum, inv.total_amount) if items_gross_sum > 0 else inv.total_amount
        if inv.total_amount > 0 and items_gross_sum > inv.total_amount:
            inv.discount_amount = max(items_discount_sum, items_gross_sum - inv.total_amount)
        else:
            inv.discount_amount = items_discount_sum

        # اعتبارسنجی نهایی مبلغ فاکتور
        if inv.total_amount <= 0:
            db.session.rollback()
            flash('مبلغ کل فاکتور نمی‌تواند صفر یا خالی باشد. لطفاً اقلام یا مبلغ فاکتور را وارد فرمایید.', 'warning')
            return redirect(request.referrer or url_for('seller_dashboard'))

        inv.categories_json = json.dumps(list(categories_used), ensure_ascii=False)
        inv.actual_buy_cost = total_actual_buy_cost
        inv.real_profit = inv.total_amount - inv.actual_buy_cost
        inv.has_custom_items = has_any_custom

        # ممیزی هوشمند آنی فاکتور پس از ویرایش
        audit_warnings = []
        if inv.invoice_type == 'sale' and inv.status == 'final':
            if inv.actual_buy_cost > 0 and inv.real_profit < 0:
                audit_warnings.append(f"فروش با زیان: مبلغ فاکتور ({inv.total_amount:,}) کمتر از بهای تمام‌شده ({inv.actual_buy_cost:,}) است.")
            if inv.subtotal_amount > 1000000 and (inv.discount_amount or 0) > (inv.subtotal_amount * 0.25):
                disc_p = round(((inv.discount_amount or 0) / inv.subtotal_amount) * 100, 1)
                audit_warnings.append(f"تخفیف بالا: {disc_p}٪ تخفیف اعمال شده است.")
        inv.ai_audit_flags = " | ".join(audit_warnings) if audit_warnings else None

        # ایجاد چک‌های جدید
        for chk_data in cheques_to_create:
            chk = Cheque(
                invoice_id=inv.id,
                sayad_number=chk_data['sayad'],
                bank_name=chk_data['bank'],
                customer_name=inv.customer_name,
                customer_phone=inv.customer_phone,
                amount=chk_data['amount'],
                due_shamsi_date=chk_data['due_date'],
                shop_id=inv.shop_id,
                status='pending'
            )
            db.session.add(chk)

        # بروزرسانی حساب مشتری
        if customer:
            if inv_type == 'sale':
                customer.total_purchases += inv.total_amount
                if inv.remaining_balance > 0:
                    customer.outstanding_balance += inv.remaining_balance
            elif inv_type == 'return':
                customer.total_purchases = max(0, customer.total_purchases - inv.total_amount)
                if inv.remaining_balance > 0:
                    customer.outstanding_balance = max(0, customer.outstanding_balance - inv.remaining_balance)
            try:
                ai_customer_credit_risk(customer.id)
            except Exception:
                pass

        # در صورتی که شماره فاکتور تغییر کرده است، reference_id لاگ‌های انبار مربوطه را همگام کن
        if new_inv_number and new_inv_number != old_inv_number:
            StockLog.query.filter_by(reference_id=old_inv_number).update({'reference_id': new_inv_number})

        db.session.commit()

        log_activity(
            f"ویرایش فاکتور {inv.invoice_number} (قبلی: {old_inv_number}) توسط {session.get('full_name')} (مبلغ قدیم: {old_total:,} ت | جدید: {total_amount:,} ت)",
            session.get('full_name'),
            "فروش / امنیت"
        )
        flash(f'فاکتور {inv.invoice_number} با موفقیت ویرایش شد و تغییرات انبار و حساب اعمال گردید.', 'success')

        if user.role == 'admin':
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('seller_dashboard'))

    except Exception as e:
        db.session.rollback()
        app.logger.error(f"Error editing invoice {invoice_id}: {e}", exc_info=True)
        flash(f'خطا در ویرایش فاکتور: {str(e)}', 'error')
        return redirect(request.referrer or url_for('seller_dashboard'))


@pos_bp.route('/invoice/print/a4/<int:invoice_id>')
@pos_bp.route('/invoice/print_a4/<int:invoice_id>')
@pos_bp.route('/print_a4_invoice/<int:invoice_id>', endpoint='print_a4_invoice')
def print_invoice_a4(invoice_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    invoice = Invoice.query.get_or_404(invoice_id)
    settings = Settings.query.first()
    return render_template('print_a4.html', invoice=invoice, settings=settings)


@pos_bp.route('/invoice/print/thermal/<int:invoice_id>')
@pos_bp.route('/print_pos/<int:invoice_id>')
@pos_bp.route('/invoice/print/pos/<int:invoice_id>')
def print_invoice_thermal(invoice_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    invoice = Invoice.query.get_or_404(invoice_id)
    settings = Settings.query.first()
    return render_template('print_pos.html', invoice=invoice, settings=settings)


@pos_bp.route('/invoice/view/<string:invoice_number>')
def public_view_invoice(invoice_number):
    """مشاهده عمومی فاکتور چاپی معتبر و دانلود PDF بدون نیاز به ورود، جهت باز شدن از لینک پیامک"""
    clean_num = invoice_number.strip()
    invoice = Invoice.query.filter_by(invoice_number=clean_num).first()
    if not invoice and clean_num.isdigit():
        invoice = Invoice.query.get(int(clean_num))
    if not invoice:
        return render_template('public_invoice_view.html', invoice=None, error="فاکتور مورد نظر در سامانه یافت نشد.")
    settings = Settings.query.first()
    return render_template('public_invoice_view.html', invoice=invoice, settings=settings)


@pos_bp.route('/invoice/send_sms/<int:invoice_id>', methods=['POST', 'GET'])
def send_invoice_sms_action(invoice_id):
    """ارسال دستی یا مجدد پیامک گارانتی و لینک فاکتور توسط فروشنده یا ادمین"""
    if 'user_id' not in session:
        return redirect(url_for('login'))
    inv = Invoice.query.get_or_404(invoice_id)
    success, msg = send_invoice_sms(inv)
    if success:
        flash(f'پیامک گارانتی و لینک فاکتور با موفقیت به {inv.customer_phone} ارسال شد.', 'success')
    else:
        flash(f'ارسال پیامک با خطا مواجه شد: {msg}', 'error')
    return redirect(request.referrer or url_for('seller_dashboard'))


@pos_bp.route('/api/invoice/<int:invoice_id>/details')
def api_invoice_details(invoice_id):
    """دریافت جزئیات کامل فاکتور و تصویر دفتری جهت مقایسه دوطرفه هوشمند"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً وارد شوید.'}), 401
    inv = Invoice.query.get_or_404(invoice_id)
    items_list = []
    for item in inv.items:
        items_list.append({
            'name': item.item_name,
            'category': item.category or '',
            'quantity': item.quantity,
            'unit_sell_price': item.unit_sell_price,
            'discount': item.discount,
            'total_price': item.total_price,
            'is_custom': item.is_custom
        })
    img_url = url_for('serve_invoice_image', filename=inv.paper_invoice_image) if inv.paper_invoice_image else None
    return jsonify({
        'success': True,
        'invoice': {
            'id': inv.id,
            'invoice_number': inv.invoice_number,
            'customer_name': inv.customer_name,
            'customer_phone': inv.customer_phone or '',
            'shamsi_date_time': inv.shamsi_date_time,
            'status': inv.status,
            'invoice_type': inv.invoice_type,
            'paper_invoice_image': inv.paper_invoice_image,
            'image_url': img_url,
            'subtotal_amount': inv.subtotal_amount,
            'discount_amount': inv.discount_amount,
            'total_amount': inv.total_amount,
            'paid_pos': inv.paid_pos,
            'paid_card': inv.paid_card,
            'paid_cash': inv.paid_cash,
            'paid_cheque': inv.paid_cheque,
            'remaining_balance': inv.remaining_balance,
            'is_settled': inv.is_settled,
            'payment_method': inv.payment_method,
            'seller_name': inv.seller.full_name if inv.seller else '',
            'items': items_list
        }
    })


