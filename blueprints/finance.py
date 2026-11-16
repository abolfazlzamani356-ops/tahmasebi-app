# -*- coding: utf-8 -*-
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response
from blueprints.common import *

finance_bp = Blueprint('finance', __name__)

@finance_bp.route('/admin/bank_account/add', methods=['POST'])
def add_bank_account():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    
    title = request.form.get('title', 'حساب بانکی طهماسبی').strip()
    bank_name = request.form.get('bank_name', 'ملی').strip()
    account_owner = request.form.get('account_owner', 'طهماسبی').strip()
    account_type = request.form.get('account_type', 'both')
    card_number = request.form.get('card_number', '').strip()
    sheba_number = request.form.get('sheba_number', '').strip()

    if sheba_number and not sheba_number.upper().startswith('IR'):
        sheba_number = 'IR' + sheba_number

    tenant_id = get_current_tenant_id()
    acc = BankAccount(
        tenant_id=tenant_id,
        title=title,
        bank_name=bank_name,
        account_owner=account_owner,
        account_type=account_type,
        card_number=card_number,
        sheba_number=sheba_number,
        is_active=True
    )
    db.session.add(acc)
    db.session.commit()
    
    log_activity(f"افزودن حساب/کارت بانکی {title} ({bank_name})", session.get('full_name'), "تنظیمات")
    flash('حساب بانکی جدید با موفقیت به سیستم اضافه شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@finance_bp.route('/admin/bank_account/delete/<int:account_id>', methods=['POST'])
def delete_bank_account(account_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    
    acc = BankAccount.query.get_or_404(account_id)
    title = acc.title
    db.session.delete(acc)
    db.session.commit()
    
    log_activity(f"حذف حساب بانکی {title}", session.get('full_name'), "تنظیمات")
    flash(f'حساب بانکی {title} حذف گردید.', 'warning')
    return redirect(url_for('admin_dashboard'))


@finance_bp.route('/admin/shops/rent/update', methods=['POST'])
def update_shops_rent():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    
    for shop in Shop.query.all():
        field_name = f'rent_shop_{shop.id}'
        if field_name in request.form:
            raw_val = request.form.get(field_name, '0')
            shop.rent_amount = safe_int(raw_val, shop.rent_amount or 0)
    db.session.commit()
    log_activity("به‌روزرسانی مبلغ اجاره ماهانه شعب", session.get('full_name'), "مالی")
    flash('مبالغ اجاره ماهانه شعب با موفقیت ذخیره و در محاسبات سود اعمال شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@finance_bp.route('/api/customer/lookup')
def api_customer_lookup():
    """استعلام سریع سوابق و مانده بدهی مشتری با شماره تلفن یا نام"""
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    q = (request.args.get('q') or '').strip()
    phone = to_english_digits(request.args.get('phone', '')).strip()
    name = request.args.get('name', '').strip()
    if not phone and not name and q:
        digits_q = to_english_digits(q)
        if any(c.isdigit() for c in digits_q) and len(digits_q) >= 4:
            phone = digits_q
        else:
            name = q
    tenant_id = get_current_tenant_id()
    customer = None
    if phone:
        clean_phone = phone.replace(' ', '').replace('-', '')
        customer = Customer.query.filter_by(tenant_id=tenant_id).filter(Customer.phone.contains(clean_phone)).first()
        if not customer:
            customer = Customer.query.filter(Customer.phone.contains(clean_phone)).first()
    if not customer and name and len(name) >= 2:
        clean_name = normalize_persian_text(name)
        customer = Customer.query.filter_by(tenant_id=tenant_id).filter(
            (Customer.name.contains(name)) | (Customer.name.contains(clean_name))
        ).first()
        if not customer:
            customer = Customer.query.filter(
                (Customer.name.contains(name)) | (Customer.name.contains(clean_name))
            ).first()
    
    if customer:
        risk_info = ai_customer_credit_risk(customer.id) if (not customer.ai_risk_summary) else {
            'score': customer.ai_credit_score or 100,
            'tier': customer.ai_risk_tier or 'A',
            'summary': customer.ai_risk_summary or '',
            'risk_label': 'بسیار کم‌ریسک و مشتری طلایی' if (customer.ai_credit_score or 100) >= 85 else ('خوش‌حساب و معتبر' if (customer.ai_credit_score or 100) >= 70 else ('ریسک متوسط (با احتیاط)' if (customer.ai_credit_score or 100) >= 50 else 'پرریسک (فقط نقدی)'))
        }
        return jsonify({
            'found': True,
            'id': customer.id,
            'name': customer.name,
            'phone': customer.phone or '',
            'outstanding_balance': customer.outstanding_balance or 0,
            'total_purchases': customer.total_purchases or 0,
            'customer_type': customer.customer_type or 'regular',
            'ai_credit_score': risk_info.get('score', 100),
            'ai_risk_tier': risk_info.get('tier', 'A'),
            'ai_risk_label': risk_info.get('risk_label', 'خوش‌حساب و معتبر'),
            'ai_risk_summary': risk_info.get('summary', '')
        })
    return jsonify({'found': False})


@finance_bp.route('/api/customer/search')
def api_customer_search():
    """جستجوی سریع و بلادرنگ مشتریان جهت تکمیل خودکار فرم صدور فاکتور"""
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    q = request.args.get('q', '').strip()
    if not q or len(q) < 2:
        return jsonify([])
    clean_q = normalize_persian_text(q)
    tenant_id = get_current_tenant_id()
    customers = Customer.query.filter(
        Customer.tenant_id == tenant_id,
        db.or_(
            Customer.name.contains(clean_q),
            Customer.phone.contains(clean_q),
            Customer.address.contains(clean_q)
        )
    ).limit(15).all()
    return jsonify([c.to_dict() for c in customers])


@finance_bp.route('/admin/payroll')
@finance_bp.route('/payroll')
def payroll_view():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    
    now_j = jdatetime.datetime.now()
    selected_month = request.args.get('month', now_j.month, type=int)
    tenant_id = get_current_tenant_id()
    settings = Settings.query.filter_by(tenant_id=tenant_id).first() or Settings.query.first()
    sellers = User.query.filter(User.tenant_id == tenant_id, User.is_active == True, User.role != 'admin').order_by(User.role, User.full_name).all()
    
    payroll_items = []
    total_payroll_payable = 0
    total_commissions_settled = 0
    total_tier_bonuses = 0

    for u in sellers:
        stats = calculate_seller_exact_stats(u.id, now_j.year, selected_month, u.commission_rate, settings)
        
        # محاسبه مساعده‌های ثبت شده ماه
        adv_expenses = Expense.query.filter_by(
            shamsi_year=now_j.year,
            shamsi_month=selected_month,
            category='مساعده'
        ).filter(Expense.title.contains(u.full_name)).all()
        advances = sum(e.amount for e in adv_expenses)
        
        base_sal = u.base_salary or 0
        final_payable = base_sal + stats['settled_commission'] - advances
        
        total_payroll_payable += final_payable
        total_commissions_settled += stats['base_commission']
        total_tier_bonuses += stats['tier_bonus_amount']

        payroll_items.append({
            'user': u,
            'stats': stats,
            'base_salary': base_sal,
            'advances': advances,
            'final_payable': final_payable
        })

    return render_template(
        'payroll.html',
        payroll_items=payroll_items,
        months=PERSIAN_MONTHS,
        selected_month=selected_month,
        current_month_name=PERSIAN_MONTHS.get(selected_month, ''),
        current_year=now_j.year,
        total_payroll_payable=total_payroll_payable,
        total_commissions_settled=total_commissions_settled,
        total_tier_bonuses=total_tier_bonuses
    )


@finance_bp.route('/admin/payroll/base_salary/<int:user_id>', methods=['POST'])
def update_user_base_salary(user_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    user = User.query.get_or_404(user_id)
    month = request.form.get('month', 1)
    base_sal_raw = request.form.get('base_salary', '0').replace(',', '')
    user.base_salary = int(base_sal_raw) if base_sal_raw else 0
    db.session.commit()
    log_activity(f"تغییر حقوق پایه {user.full_name} به {user.base_salary:,} تومان", session.get('full_name'), "حقوق")
    flash(f'حقوق پایه {user.full_name} به‌روزرسانی شد.', 'success')
    return redirect(url_for('payroll_view', month=month))


@finance_bp.route('/admin/payroll/advance/<int:user_id>', methods=['POST'])
def add_user_advance(user_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    user = User.query.get_or_404(user_id)
    month = int(request.form.get('month', 1))
    now_j = jdatetime.datetime.now()
    adv_raw = request.form.get('advance_amount', '0').replace(',', '')
    amount = int(adv_raw) if adv_raw else 0
    notes = request.form.get('notes', '')
    
    exp = Expense(
        title=f"مساعده {user.full_name} ({notes})",
        amount=amount,
        category='مساعده',
        shamsi_year=now_j.year,
        shamsi_month=month,
        shamsi_date_time=now_j.strftime("%Y/%m/%d - %H:%M:%S"),
        shop_id=user.shop_id or 1,
        created_by=session.get('full_name')
    )
    db.session.add(exp)
    db.session.commit()
    log_activity(f"ثبت مساعده {amount:,} تومان برای {user.full_name}", session.get('full_name'), "حقوق")
    flash(f'مساعده {user.full_name} با موفقیت ثبت گردید.', 'success')
    return redirect(url_for('payroll_view', month=month))


@finance_bp.route('/admin/customers')
def customers_view():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    search_q = request.args.get('search', '').strip()
    filter_type = request.args.get('type', 'all').strip()
    
    tenant_id = get_current_tenant_id()
    query = Customer.query.filter_by(tenant_id=tenant_id)
    if search_q:
        clean_q = normalize_persian_text(search_q)
        query = query.filter(
            (Customer.name.contains(clean_q)) |
            (Customer.phone.contains(clean_q)) |
            (Customer.address.contains(clean_q))
        )
        
    if filter_type == 'debtors':
        query = query.filter(Customer.outstanding_balance > 0)
    elif filter_type in ['vip', 'builder', 'partner', 'regular']:
        query = query.filter_by(customer_type=filter_type)
        
    customers = query.order_by(Customer.total_purchases.desc()).all()
    
    total_customers = Customer.query.filter_by(tenant_id=tenant_id).count()
    total_debtors = Customer.query.filter(Customer.tenant_id == tenant_id, Customer.outstanding_balance > 0).count()
    total_debt_amount = db.session.query(func.sum(Customer.outstanding_balance)).filter(Customer.tenant_id == tenant_id).scalar() or 0
    total_purchases_all = db.session.query(func.sum(Customer.total_purchases)).filter(Customer.tenant_id == tenant_id).scalar() or 0
    
    return render_template(
        'customers.html',
        customers=customers,
        search_q=search_q,
        filter_type=filter_type,
        total_customers=total_customers,
        total_debtors=total_debtors,
        total_debt_amount=total_debt_amount,
        total_purchases_all=total_purchases_all
    )


@finance_bp.route('/admin/customer/add', methods=['POST'])
def add_customer():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    name = normalize_persian_text(request.form.get('name', '')).strip()
    phone = to_english_digits(request.form.get('phone', '')).strip()
    address = request.form.get('address', '').strip()
    customer_type = request.form.get('customer_type', 'regular').strip()
    credit_limit = safe_int(request.form.get('credit_limit'), 50_000_000)
    
    if not name:
        flash('نام مشتری الزامی است.', 'error')
        return redirect(url_for('customers_view'))
        
    tenant_id = get_current_tenant_id()
    existing = None
    if phone:
        existing = Customer.query.filter_by(tenant_id=tenant_id, phone=phone).first()
    if not existing:
        existing = Customer.query.filter_by(tenant_id=tenant_id, name=name).first()
        
    if existing:
        flash(f'مشتری با این نام یا شماره تماس قبلاً ثبت شده است (نام: {existing.name}).', 'warning')
        return redirect(url_for('customers_view'))
        
    cust = Customer(
        tenant_id=tenant_id,
        name=name,
        phone=phone or None,
        address=address or None,
        customer_type=customer_type,
        credit_limit=credit_limit,
        total_purchases=0,
        outstanding_balance=0
    )
    db.session.add(cust)
    db.session.commit()
    log_activity(f"ثبت مشتری جدید: {name} (نوع: {customer_type})", session.get('full_name'), "CRM")
    flash(f'مشتری «{name}» با موفقیت در سیستم CRM ثبت شد.', 'success')
    return redirect(url_for('customers_view'))


@finance_bp.route('/admin/customer/edit/<int:customer_id>', methods=['POST'])
def edit_customer(customer_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    cust = Customer.query.get_or_404(customer_id)
    name = normalize_persian_text(request.form.get('name', cust.name)).strip()
    phone = to_english_digits(request.form.get('phone', cust.phone or '')).strip()
    address = request.form.get('address', cust.address or '').strip()
    customer_type = request.form.get('customer_type', cust.customer_type or 'regular').strip()
    credit_limit = safe_int(request.form.get('credit_limit'), cust.credit_limit or 50_000_000)
    
    cust.name = name
    cust.phone = phone or None
    cust.address = address or None
    cust.customer_type = customer_type
    cust.credit_limit = credit_limit
    
    db.session.commit()
    log_activity(f"ویرایش مشخصات مشتری {name}", session.get('full_name'), "CRM")
    flash(f'مشخصات مشتری «{name}» با موفقیت به‌روزرسانی شد.', 'success')
    return redirect(request.referrer or url_for('customers_view'))


@finance_bp.route('/api/customer/<int:customer_id>/invoices')
def api_customer_invoices(customer_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    cust = Customer.query.get_or_404(customer_id)
    # پیوند هوشمند فاکتورها چه بر اساس آیدی و چه بر اساس شماره تماس مشتری
    criteria = [Invoice.customer_id == cust.id]
    if cust.phone:
        criteria.append(Invoice.customer_phone == cust.phone)
    invoices = Invoice.query.filter(db.or_(*criteria)).order_by(Invoice.created_at.desc()).all()
    inv_list = []
    for inv in invoices:
        inv_list.append({
            'id': inv.id,
            'invoice_number': inv.invoice_number,
            'total_amount': inv.total_amount,
            'paid_amount': inv.paid_amount or 0,
            'remaining_balance': inv.remaining_balance or 0,
            'is_settled': inv.is_settled,
            'status': inv.status,
            'invoice_type': inv.invoice_type,
            'shamsi_date_time': inv.shamsi_date_time
        })
    return jsonify({
        'customer_id': cust.id,
        'customer_name': cust.name,
        'total_purchases': cust.total_purchases,
        'outstanding_balance': cust.outstanding_balance,
        'invoices': inv_list
    })


@finance_bp.route('/admin/cheques')
@finance_bp.route('/cheques')
def cheques_view():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    # اجازه دسترسی به مدیر کل و پرسنل با دسترسی مدیریت انبار/حسابداری
    user_role = session.get('role')
    can_manage_inv = session.get('can_manage_inventory', False)
    if user_role != 'admin' and not can_manage_inv:
        flash('دسترسی به بخش مدیریت چک‌های صیادی فقط برای مدیریت کل و مدیران سیستم مجاز است.', 'warning')
        return redirect(url_for('seller_dashboard'))
    
    try:
        status_filter = request.args.get('status', 'all')
        search_q = request.args.get('q', '').strip()
        tenant_id = get_current_tenant_id()
        shops = Shop.query.filter_by(tenant_id=tenant_id).all()
        tenant_shop_ids = [s.id for s in shops] or [1, 2]
        
        query = Cheque.query.filter(Cheque.shop_id.in_(tenant_shop_ids))
        if status_filter != 'all':
            query = query.filter_by(status=status_filter)
            
        if search_q:
            query = query.filter(
                (Cheque.sayad_number.contains(search_q)) |
                (Cheque.customer_name.contains(search_q)) |
                (Cheque.bank_name.contains(search_q)) |
                (Cheque.customer_phone.contains(search_q))
            )
            
        cheques = query.order_by(Cheque.due_shamsi_date.asc(), Cheque.id.desc()).all()
        
        all_cheques = Cheque.query.filter(Cheque.shop_id.in_(tenant_shop_ids)).all()
        pending_sum = sum((c.amount or 0) for c in all_cheques if c.status == 'pending')
        passed_sum = sum((c.amount or 0) for c in all_cheques if c.status == 'passed')
        bounced_sum = sum((c.amount or 0) for c in all_cheques if c.status == 'bounced')
        assigned_sum = sum((c.amount or 0) for c in all_cheques if c.status == 'assigned')
        
        now_j = jdatetime.datetime.now()
        cal_year = request.args.get('cal_year', now_j.year, type=int)
        cal_month = request.args.get('cal_month', now_j.month, type=int)
        if cal_month < 1:
            cal_month = 12
            cal_year -= 1
        elif cal_month > 12:
            cal_month = 1
            cal_year += 1

        first_day_date = jdatetime.date(cal_year, cal_month, 1)
        first_day_weekday = first_day_date.weekday() # 0 is Saturday, 6 is Friday
        if cal_month <= 6:
            month_days_count = 31
        elif cal_month <= 11:
            month_days_count = 30
        else:
            month_days_count = 29 if not jdatetime.date(cal_year, 1, 1).isleap() else 30

        calendar_cheques_by_day = {d: [] for d in range(1, month_days_count + 1)}
        for c in all_cheques:
            if not c.due_shamsi_date:
                continue
            norm_date = c.due_shamsi_date.replace('-', '/').strip()
            try:
                parts = [int(p) for p in norm_date.split('/')]
                if len(parts) == 3 and parts[0] == cal_year and parts[1] == cal_month:
                    day_num = parts[2]
                    if 1 <= day_num <= month_days_count:
                        calendar_cheques_by_day[day_num].append({
                            'id': c.id,
                            'sayad_number': c.sayad_number,
                            'bank_name': c.bank_name,
                            'amount': c.amount or 0,
                            'status': c.status,
                            'customer_name': c.customer_name,
                            'customer_phone': c.customer_phone or '',
                            'due_shamsi_date': c.due_shamsi_date,
                            'payee_name': c.payee_name or '',
                            'invoice_id': c.invoice_id
                        })
            except Exception:
                pass

        today_shamsi = now_j.strftime("%Y/%m/%d")
        
        current_user = User.query.get(session['user_id'])
        cal_year_fa = str(cal_year).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))
        return render_template('cheques.html',
                               cheques=cheques,
                               status_filter=status_filter,
                               search_q=search_q,
                               pending_sum=pending_sum,
                               passed_sum=passed_sum,
                               bounced_sum=bounced_sum,
                               assigned_sum=assigned_sum,
                               total_count=len(all_cheques),
                               today_shamsi=today_shamsi,
                               cal_year=cal_year,
                               cal_year_fa=cal_year_fa,
                               cal_month=cal_month,
                               calendar_month_name=PERSIAN_MONTHS.get(cal_month, ''),
                               month_days_count=month_days_count,
                               first_day_weekday=first_day_weekday,
                               calendar_cheques_by_day=calendar_cheques_by_day,
                               months=PERSIAN_MONTHS,
                               today_j_year=now_j.year,
                               today_j_month=now_j.month,
                               today_j_day=now_j.day,
                               shops=shops,
                               current_user=current_user)
    except Exception as e:
        app.logger.error(f"Error in cheques_view: {e}", exc_info=True)
        flash(f'خطا در بارگذاری سامانه چک‌ها: {str(e)}', 'danger')
        return redirect(url_for('admin_dashboard' if session.get('role') == 'admin' else 'seller_dashboard'))


@finance_bp.route('/admin/cheque/add', methods=['POST'])
def add_manual_cheque():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    sayad = request.form.get('sayad_number', '').strip()
    bank = request.form.get('bank_name', '').strip()
    amount = safe_int(request.form.get('amount', '0'))
    due_date = request.form.get('due_shamsi_date', '').strip()
    cust_name = request.form.get('customer_name', '').strip()
    cust_phone = request.form.get('customer_phone', '').strip()
    notes = request.form.get('notes', '').strip()
    tenant_id = get_current_tenant_id()
    tenant_shops = [s.id for s in Shop.query.filter_by(tenant_id=tenant_id).all()] or [1, 2]
    req_shop = safe_int(request.form.get('shop_id', '0'))
    shop_id = req_shop if req_shop in tenant_shops else tenant_shops[0]
    
    if not sayad or not amount or not due_date:
        flash('شناسه صیاد، مبلغ و تاریخ سررسید الزامی هستند.', 'danger')
        return redirect(url_for('cheques_view'))
        
    chk = Cheque(
        sayad_number=sayad,
        bank_name=bank,
        amount=amount,
        due_shamsi_date=due_date,
        customer_name=cust_name or 'ثبت دستی',
        customer_phone=cust_phone,
        shop_id=shop_id,
        notes=notes,
        status='pending'
    )
    db.session.add(chk)
    db.session.commit()
    log_activity(f"ثبت دستی چک صیادی {sayad} به مبلغ {amount:,} تومان", session.get('full_name'), "چک")
    flash('چک صیادی با موفقیت در سامانه ثبت شد.', 'success')
    return redirect(url_for('cheques_view'))


@finance_bp.route('/admin/cheque/delete/<int:cheque_id>', methods=['POST'])
def delete_cheque(cheque_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    chk = Cheque.query.get_or_404(cheque_id)
    sayad = chk.sayad_number
    db.session.delete(chk)
    db.session.commit()
    log_activity(f"حذف چک صیادی {sayad}", session.get('full_name'), "چک")
    flash(f'چک صیادی شماره {sayad} حذف شد.', 'success')
    return redirect(url_for('cheques_view'))


@finance_bp.route('/admin/customer/statement/<int:customer_id>')
def customer_statement(customer_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    customer = Customer.query.get_or_404(customer_id)
    invoices = Invoice.query.filter_by(customer_id=customer_id).order_by(Invoice.id.desc()).all()
    
    if not invoices and customer.phone:
        invoices = Invoice.query.filter(
            (Invoice.customer_phone == customer.phone) | (Invoice.customer_name == customer.name)
        ).order_by(Invoice.id.desc()).all()
        
    tenant_id = getattr(customer, 'tenant_id', None) or get_current_tenant_id()
    settings = Settings.query.filter_by(tenant_id=tenant_id).first() or Settings.query.first()
    today_shamsi = jdatetime.datetime.now().strftime("%Y/%m/%d %H:%M")
    
    total_sales = sum(inv.total_amount for inv in invoices if inv.invoice_type == 'sale' and inv.status == 'final')
    total_returns = sum(inv.total_amount for inv in invoices if inv.invoice_type == 'return' and inv.status == 'final')
    net_invoiced = total_sales - total_returns
    total_paid = sum(inv.paid_amount for inv in invoices if inv.status == 'final')
    total_remaining = sum(inv.remaining_balance for inv in invoices if inv.status == 'final')
    
    tenant_shops = [s.id for s in Shop.query.filter_by(tenant_id=tenant_id).all()] or [1, 2]
    customer_cheques = Cheque.query.filter(
        Cheque.shop_id.in_(tenant_shops),
        (Cheque.customer_name == customer.name) | (Cheque.customer_phone == customer.phone)
    ).order_by(Cheque.due_shamsi_date.asc()).all()
    
    return render_template('customer_statement.html',
                           customer=customer,
                           invoices=invoices,
                           cheques=customer_cheques,
                           settings=settings,
                           today_shamsi=today_shamsi,
                           total_sales=total_sales,
                           total_returns=total_returns,
                           net_invoiced=net_invoiced,
                           total_paid=total_paid,
                           total_remaining=total_remaining)


@finance_bp.route('/admin/cheque/status/<int:cheque_id>', methods=['POST'])
@finance_bp.route('/api/cheque/update_status', methods=['POST'])
def update_cheque_status(cheque_id=None):
    is_json = request.is_json or (request.headers.get('Accept') and 'application/json' in request.headers.get('Accept'))
    if 'user_id' not in session:
        if is_json:
            return jsonify({'success': False, 'message': 'لطفاً وارد سیستم شوید.'}), 401
        return redirect(url_for('login'))
        
    user_role = session.get('role')
    can_manage_inv = session.get('can_manage_inventory', False)
    if user_role != 'admin' and not can_manage_inv and not can_manage_stock():
        if is_json:
            return jsonify({'success': False, 'message': 'شما دسترسی مجاز برای تغییر وضعیت چک را ندارید.'}), 403
        flash('دسترسی فقط ویژه مدیریت و حسابداری است.', 'danger')
        return redirect(url_for('seller_dashboard'))

    data = request.get_json(silent=True) or request.form
    target_id = cheque_id or safe_int(data.get('cheque_id'), None)
    if not target_id:
        if is_json:
            return jsonify({'success': False, 'message': 'شناسه چک ارسال نشده است.'}), 400
        flash('شناسه چک نامعتبر است.', 'danger')
        return redirect(url_for('cheques_view'))

    chk = Cheque.query.get_or_404(target_id)
    new_status = data.get('status')
    if not new_status or new_status not in ['pending', 'passed', 'bounced', 'assigned']:
        if is_json:
            return jsonify({'success': False, 'message': 'وضعیت ارسالی نامعتبر است.'}), 400
        flash('وضعیت نامعتبر است.', 'warning')
        return redirect(url_for('cheques_view'))

    old_status = chk.status
    chk.status = new_status
    payee_name = (data.get('payee_name') or '').strip()
    if payee_name:
        chk.payee_name = payee_name

    # اگر وضعیت قبلی برگشتی بوده و اکنون تغییر کرده، بدهی اضافه شده قبلی برگشت داده شود
    if old_status == 'bounced' and new_status != 'bounced':
        if chk.invoice and chk.invoice.customer:
            chk.invoice.customer.outstanding_balance = max(0, chk.invoice.customer.outstanding_balance - chk.amount)
        if chk.invoice:
            chk.invoice.remaining_balance = max(0, (chk.invoice.remaining_balance or 0) - chk.amount)

    if new_status == 'passed':
        passed_date = (data.get('passed_date') or '').strip()
        chk.passed_shamsi_date = passed_date if passed_date else jdatetime.datetime.now().strftime("%Y/%m/%d")
    elif new_status == 'bounced':
        chk.passed_shamsi_date = None
        # فقط در صورتی که قبلاً برگشتی نبوده، جریمه بدهی اضافه شود تا دوباره اضافه نشود
        if old_status != 'bounced':
            if chk.invoice and chk.invoice.customer:
                chk.invoice.customer.outstanding_balance += chk.amount
            if chk.invoice:
                chk.invoice.is_settled = False
                chk.invoice.remaining_balance = (chk.invoice.remaining_balance or 0) + chk.amount
            log_activity(f"⚠️ برگشت چک صیادی {chk.sayad_number} به مبلغ {chk.amount:,} تومان (مشتری: {chk.customer_name})", session.get('full_name'), "هشدار مالی")
    elif new_status == 'pending':
        chk.passed_shamsi_date = None

    # بررسی و به‌روزرسانی خودکار وضعیت تسویه فاکتور متصل
    if chk.invoice:
        all_passed = all(c.status == 'passed' for c in chk.invoice.cheques)
        no_remaining = (chk.invoice.remaining_balance or 0) <= 0
        if all_passed and no_remaining:
            chk.invoice.is_settled = True
        else:
            chk.invoice.is_settled = False

    db.session.commit()
    log_activity(f"تغییر وضعیت چک {chk.sayad_number} ({chk.amount:,} ت) به {new_status}", session.get('full_name'), "مالی")
    success_msg = f'وضعیت چک {chk.sayad_number} با موفقیت به «{new_status}» تغییر یافت.'
    
    if is_json:
        return jsonify({
            'success': True,
            'cheque_id': chk.id,
            'status': chk.status,
            'passed_date': chk.passed_shamsi_date,
            'payee_name': chk.payee_name or '',
            'message': success_msg
        })

    flash(success_msg, 'success')
    return redirect(request.referrer or url_for('cheques_view'))


@finance_bp.route('/api/customer/ledger')
def api_customer_ledger():
    """استعلام پرونده اعتباری و ریز گردش حساب مشتری شامل فاکتورها، مانده و چک‌ها"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز'}), 401
        
    q = (request.args.get('query') or request.args.get('q') or '').strip()
    customer_id = safe_int(request.args.get('customer_id'), None)
    tenant_id = get_current_tenant_id()
    
    customer = None
    if customer_id:
        customer = Customer.query.get(customer_id)
    elif q:
        clean_q = to_english_digits(q).replace(' ', '').replace('-', '')
        customer = Customer.query.filter_by(tenant_id=tenant_id).filter(
            (Customer.phone.contains(clean_q)) | (Customer.name.contains(q))
        ).first()
        if not customer:
            customer = Customer.query.filter(
                (Customer.phone.contains(clean_q)) | (Customer.name.contains(q))
            ).first()

    if not customer:
        return jsonify({'success': False, 'message': 'پرونده مشتری با مشخصات ارسالی یافت نشد.'}), 404

    invoices = Invoice.query.filter(
        (Invoice.customer_id == customer.id) |
        (Invoice.customer_phone == customer.phone) |
        (Invoice.customer_name == customer.name)
    ).order_by(Invoice.id.desc()).all()

    invoices_list = []
    total_invoiced = 0
    total_paid = 0
    total_remaining = 0
    for inv in invoices:
        if inv.status == 'final':
            total_invoiced += (inv.total_amount or 0)
            total_paid += (inv.paid_amount or 0)
            total_remaining += (inv.remaining_balance or 0)
        invoices_list.append({
            'id': inv.id,
            'invoice_number': inv.invoice_number,
            'date': inv.shamsi_date_time,
            'total_amount': inv.total_amount or 0,
            'paid_amount': inv.paid_amount or 0,
            'remaining_balance': inv.remaining_balance or 0,
            'status': inv.status,
            'invoice_type': inv.invoice_type,
            'is_settled': inv.is_settled,
            'items_desc': inv.items_desc or ''
        })

    # چک‌های مشتری
    cheques = Cheque.query.filter(
        (Cheque.customer_name == customer.name) | (Cheque.customer_phone == customer.phone)
    ).order_by(Cheque.due_shamsi_date.asc()).all()

    cheques_list = [{
        'id': c.id,
        'sayad_number': c.sayad_number,
        'bank_name': c.bank_name,
        'amount': c.amount or 0,
        'due_date': c.due_shamsi_date,
        'status': c.status,
        'passed_date': c.passed_shamsi_date,
        'payee_name': c.payee_name or ''
    } for c in cheques]

    credit_limit = customer.credit_limit or 50_000_000
    current_balance = customer.outstanding_balance or total_remaining
    available_credit = max(0, credit_limit - current_balance)

    return jsonify({
        'success': True,
        'customer': {
            'id': customer.id,
            'name': customer.name,
            'phone': customer.phone or '',
            'address': customer.address or '',
            'customer_type': customer.customer_type or 'regular',
            'credit_limit': credit_limit,
            'outstanding_balance': current_balance,
            'available_credit': available_credit,
            'ai_credit_score': customer.ai_credit_score or 100,
            'ai_risk_tier': customer.ai_risk_tier or 'A',
            'ai_risk_summary': customer.ai_risk_summary or ''
        },
        'summary': {
            'total_purchased': total_invoiced,
            'total_invoiced': total_invoiced,
            'total_paid': total_paid,
            'remaining_debt': total_remaining,
            'total_remaining': total_remaining,
            'total_cheques_amount': sum((c.amount or 0) for c in cheques),
            'invoices_count': len(invoices_list),
            'cheques_count': len(cheques_list),
            'passed_cheques_count': sum(1 for c in cheques if c.status == 'passed'),
            'pending_cheques_count': sum(1 for c in cheques if c.status == 'pending'),
            'bounced_cheques_count': sum(1 for c in cheques if c.status == 'bounced')
        },
        'invoices': invoices_list,
        'cheques': cheques_list
    })


@finance_bp.route('/admin/petty_deposit/add', methods=['POST'])
def add_petty_deposit():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    now_j = jdatetime.datetime.now()
    amount = int(request.form.get('amount', '0').replace(',', ''))
    dep = PettyCashDeposit(
        title=request.form.get('title'),
        amount=amount,
        shop_id=int(request.form.get('shop_id', 1)),
        shamsi_year=now_j.year,
        shamsi_month=now_j.month,
        shamsi_date_time=now_j.strftime("%Y/%m/%d - %H:%M:%S"),
        created_by=session['full_name']
    )
    db.session.add(dep)
    db.session.commit()
    log_activity(f"شارژ تنخواه به مبلغ {amount:,} تومان", session.get('full_name'), "مالی")
    flash('شارژ تنخواه با موفقیت ثبت شد.', 'success')
    return redirect(url_for('admin_dashboard'))


@finance_bp.route('/expense/add', methods=['POST'])
def add_expense():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    raw_amt = to_english_digits(request.form.get('amount', '0')).replace(',', '').strip()
    amount = int(raw_amt) if raw_amt.isdigit() else 0
    now_j = jdatetime.datetime.now()
    exp = Expense(
        title=request.form.get('title'),
        amount=amount,
        category=request.form.get('category'),
        shamsi_year=now_j.year,
        shamsi_month=now_j.month,
        shamsi_date_time=now_j.strftime("%Y/%m/%d - %H:%M:%S"),
        shop_id=session.get('shop_id', 1),
        created_by=session['full_name']
    )
    db.session.add(exp)
    db.session.commit()
    log_activity(f"ثبت هزینه تنخواه {exp.title} به مبلغ {exp.amount:,} تومان", session.get('full_name'), "مالی")
    flash('هزینه در تنخواه ثبت شد.', 'success')
    return redirect(url_for('index'))


@finance_bp.route('/admin/export/excel')
def export_excel():
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    now_j = jdatetime.datetime.now()
    month = request.args.get('month', default=now_j.month, type=int)
    month_name = PERSIAN_MONTHS.get(month, '')
    settings = Settings.query.first()
    
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"پورسانت {month_name}"
    ws.views.sheetView[0].rightToLeft = True

    headers = ['نام پرسنل', 'شعبه طهماسبی', 'تعداد اسناد', 'فروش خالص (تومان)', 'درصد پایه', 'درصد با پله تارگت', 'مبلغ پورسانت قطعی (تومان)']
    ws.append(headers)

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(name="Tahoma", size=10, bold=True, color="FFFFFF")

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    sellers = User.query.filter_by(role='seller', is_active=True).all()
    for s in sellers:
        s_stats = calculate_seller_exact_stats(s.id, now_j.year, month, s.commission_rate, settings, user=s)
        ws.append([s.full_name, s.shop.name if s.shop else '', s_stats['sales_count'], s_stats['net_sales'], f"{s.commission_rate}%", f"{s_stats['effective_rate']}%", s_stats['settled_commission']])

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(max_len + 5, 15)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"Tahmasebi_Report_{month_name}_{now_j.year}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@finance_bp.route('/admin/export/invoices_excel')
def export_invoices_excel():
    """خروجی جامع اکسل از فاکتورها، مبالغ پرداختی تفکیکی، سود و مشتریان"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    now_j = jdatetime.datetime.now()
    month = request.args.get('month', default=now_j.month, type=int)
    month_name = PERSIAN_MONTHS.get(month, '')
    
    invoices = Invoice.query.options(
        selectinload(Invoice.items),
        selectinload(Invoice.cheques),
        joinedload(Invoice.seller),
        joinedload(Invoice.shop)
    ).filter(
        Invoice.shamsi_year == now_j.year,
        Invoice.shamsi_month == month
    ).order_by(Invoice.created_at.desc()).all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"فاکتورهای {month_name}"
    ws.views.sheetView[0].rightToLeft = True

    headers = [
        'شماره فاکتور', 'تاریخ و ساعت', 'نوع سند', 'وضعیت', 'نام مشتری', 'شماره تماس',
        'شعبه', 'فروشنده اصلی', 'فروشنده دوم', 'درصد سهم', 'مبلغ کل فاکتور',
        'تخفیف کل', 'کارتخوان', 'کارت به کارت', 'نقد', 'چک صیادی', 'مانده بدهی',
        'وضعیت تسویه', 'بهای خرید کل', 'سود واقعی فاکتور', 'شرح اقلام'
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Tahoma", size=9, bold=True, color="FFFFFF")

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    user_map = {u.id: u.full_name for u in User.query.all()}

    for inv in invoices:
        items_summary = ", ".join([f"{it.item_name} ({it.quantity}x)" for it in inv.items]) if inv.items else (inv.items_desc or '')
        second_seller_name = user_map.get(inv.second_seller_id, '') if inv.second_seller_id else ''
        ws.append([
            inv.invoice_number,
            inv.shamsi_date_time,
            'فروش' if inv.invoice_type == 'sale' else 'مرجوعی',
            'قطعی' if inv.status == 'final' else 'پیش‌فاکتور',
            inv.customer_name,
            inv.customer_phone or '',
            inv.shop.name if inv.shop else '',
            inv.seller.full_name if inv.seller else '',
            second_seller_name,
            f"{inv.split_ratio}%" if inv.second_seller_id else '100%',
            inv.total_amount,
            inv.discount_amount or 0,
            inv.paid_pos or 0,
            inv.paid_card or 0,
            inv.paid_cash or 0,
            inv.paid_cheque or 0,
            inv.remaining_balance or 0,
            'تسویه کامل' if inv.is_settled else 'دارای مانده',
            inv.actual_buy_cost or 0,
            inv.real_profit or 0,
            items_summary
        ])

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(min(max_len + 4, 45), 12)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"Invoices_Tahmasebi_{month_name}_{now_j.year}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@finance_bp.route('/admin/export/inventory_excel')
def export_inventory_excel():
    """خروجی جامع انبارگردانی، موجودی شعب و ارزش‌گذاری موجودی انبارها"""
    if not can_manage_stock():
        return redirect(url_for('login'))
        
    now_j = jdatetime.datetime.now()
    catalog_items = ProductCatalog.query.order_by(ProductCatalog.brand, ProductCatalog.category, ProductCatalog.name).all()
    all_inv = InventoryItem.query.all()
    inv_map = {(i.name, i.shop_id): i for i in all_inv}

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "موجودی انبارها"
    ws.views.sheetView[0].rightToLeft = True

    headers = [
        'کد کالا', 'نام کامل کالا', 'دسته‌بندی', 'برند',
        'موجودی شعبه ۱', 'موجودی شعبه ۲', 'جمع کل موجودی',
        'حداقل هشدار', 'وضعیت موجودی', 'قیمت خرید واحد (تومان)', 'قیمت فروش مصوب (تومان)',
        'ارزش موجودی خرید (تومان)', 'ارزش موجودی فروش (تومان)'
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(name="Tahoma", size=9, bold=True, color="FFFFFF")

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for cat in catalog_items:
        i1 = inv_map.get((cat.name, 1))
        i2 = inv_map.get((cat.name, 2))
        s1 = i1.stock_quantity if i1 else 0
        s2 = i2.stock_quantity if i2 else 0
        tot_stock = s1 + s2
        
        status_txt = 'ناموجود' if tot_stock <= 0 else ('هشدار کسری' if tot_stock <= 2 else 'موجود')
        buy_p = cat.buy_price if is_admin() else 0
        sell_p = cat.sell_price

        ws.append([
            cat.code or '',
            cat.name,
            cat.category,
            cat.brand or '',
            s1,
            s2,
            tot_stock,
            2,
            status_txt,
            buy_p,
            sell_p,
            buy_p * tot_stock if is_admin() else 0,
            sell_p * tot_stock
        ])

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(min(max_len + 4, 45), 14)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"Inventory_Tahmasebi_{now_j.year}_{now_j.month:02d}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@finance_bp.route('/admin/export/debtors_excel')
def export_debtors_excel():
    """خروجی اکسل بدهکاران و مانده مطالبات معوقه مشتریان"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    now_j = jdatetime.datetime.now()
    debtors = Customer.query.filter(Customer.outstanding_balance > 0).order_by(Customer.outstanding_balance.desc()).all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "بدهکاران و مطالبات معوقه"
    ws.views.sheetView[0].rightToLeft = True

    headers = ['نام مشتری', 'شماره تماس', 'نوع مشتری', 'مانده بدهی (تومان)', 'سقف اعتبار (تومان)', 'جمع کل خریدها (تومان)', 'نشانی']
    ws.append(headers)

    header_fill = PatternFill(start_color="991B1B", end_color="991B1B", fill_type="solid")
    header_font = Font(name="Tahoma", size=9, bold=True, color="FFFFFF")

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for c in debtors:
        ws.append([
            c.name,
            c.phone or '',
            c.customer_type or 'عادی',
            c.outstanding_balance,
            c.credit_limit or 0,
            c.total_purchases or 0,
            c.address or ''
        ])

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(min(max_len + 4, 40), 16)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"Debtors_Tahmasebi_{now_j.year}_{now_j.month:02d}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@finance_bp.route('/admin/export/payroll_excel')
def export_payroll_excel():
    """خروجی اکسل کامل پرونده حقوق و دستمزد ماهانه همراه با شماره حساب و شبا"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    now_j = jdatetime.datetime.now()
    month = request.args.get('month', default=now_j.month, type=int)
    month_name = PERSIAN_MONTHS.get(month, '')
    settings = Settings.query.first()
    
    staff = User.query.filter(User.is_active == True, User.role != 'admin').order_by(User.role, User.full_name).all()
    all_adv_expenses = Expense.query.filter_by(
        shamsi_year=now_j.year,
        shamsi_month=month,
        category='مساعده'
    ).all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"حقوق {month_name}"
    ws.views.sheetView[0].rightToLeft = True

    headers = [
        'نام پرسنل', 'سمت', 'شعبه', 'کد ملی', 'شماره کارت بانکی', 'شماره شبا',
        'حقوق پایه ثابت', 'فروش خالص ماه', 'درصد پورسانت', 'پورسانت فروش',
        'پاداش پله‌ای تارگت', 'مساعده دریافتی', 'خالص پرداختی نهایی (تومان)'
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="1E1B4B", end_color="1E1B4B", fill_type="solid")
    header_font = Font(name="Tahoma", size=9, bold=True, color="FFFFFF")

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for u in staff:
        stats = calculate_seller_exact_stats(u.id, now_j.year, month, u.commission_rate, settings, user=u)
        advances = sum(e.amount for e in all_adv_expenses if u.full_name in (e.title or ''))

        base_sal = u.base_salary or 0
        final_payable = base_sal + stats['settled_commission'] - advances

        role_fa = 'خدمات و تحویل بار' if u.role in ['logistics', 'services'] else ('ادمین انبار' if u.can_manage_inventory else 'فروشنده')

        ws.append([
            u.full_name,
            role_fa,
            u.shop.name if u.shop else '',
            u.national_id or '',
            u.card_number or '',
            u.sheba_number or '',
            base_sal,
            stats['net_sales'] if u.role not in ['logistics', 'services'] else 0,
            f"{stats['effective_rate']}%" if u.role not in ['logistics', 'services'] else '-',
            stats['base_commission'] if u.role not in ['logistics', 'services'] else 0,
            stats['tier_bonus_amount'] if u.role not in ['logistics', 'services'] else 0,
            advances,
            final_payable
        ])

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(min(max_len + 4, 35), 14)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"Payroll_Tahmasebi_{month_name}_{now_j.year}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@finance_bp.route('/admin/export/monthly_summary_excel')
def export_monthly_summary_excel():
    """خروجی اکسل مدیریتی جامع از خلاصه وضعیت مالی و سود و زیان ماهانه"""
    if not has_vanity_production_access():
        return redirect(url_for('login'))
        
    now_j = jdatetime.datetime.now()
    month = request.args.get('month', default=now_j.month, type=int)
    year = request.args.get('year', default=now_j.year, type=int)
    month_name = PERSIAN_MONTHS.get(month, '')
    
    summary = calculate_store_financial_summary(year, month)
    
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"خلاصه مالی {month_name}"
    ws.views.sheetView[0].rightToLeft = True

    # تیتر اصلی
    ws.merge_cells('A1:C1')
    title_cell = ws['A1']
    title_cell.value = f"گزارش جامع وضعیت مالی و سود و زیان فروشگاه طهماسبی - {month_name} {year}"
    title_cell.font = Font(name="Tahoma", size=12, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    ws.append([])
    ws.append(['شاخص مالی', 'مقدار (تومان / درصد)', 'توضیحات'])
    
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(name="Tahoma", size=10, bold=True, color="FFFFFF")
    for col_idx in range(1, 4):
        c = ws.cell(row=3, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center")

    rows = [
        ('فروش ناخالص کل', summary['gross_sales'], 'مجموع کل فاکتورهای فروش صادر شده'),
        ('کل مبالغ مرجوعی', summary['returns_amount'], 'مجموع فاکتورهای مرجوع شده به انبار'),
        ('فروش خالص فروشگاه', summary['net_sales'], 'فروش ناخالص منهای مرجوعی‌ها'),
        ('دریافتی کارتخوان (POS)', summary['paid_pos'], 'وجوه واریزی از طریق دستگاه‌های پوز'),
        ('دریافتی کارت به کارت', summary['paid_card'], 'وجوه واریزی حسابی و کارت به کارت'),
        ('دریافتی نقد', summary['paid_cash'], 'وجوه نقد صندوق'),
        ('چک‌های صیادی تسویه شده', summary['paid_cheque'], 'چک‌های صیادی وصول یا دریافت شده'),
        ('مانده بدهی وصول‌نشده مشتریان', summary['remaining_balance'], 'مطالبات معوقه ثبت شده در فاکتورهای ماه'),
        ('سود ناخالص بازرگانی (تخمینی/واقعی)', summary['real_profit'], 'سود ناخالص پس از کسر بهای خرید اقلام'),
        ('حاشیه سود ناخالص', f"{summary['gross_margin_percent']}%", 'نسبت سود به فروش خالص'),
        ('کل هزینه‌های جاری و تنخواه', summary['total_expenses'], 'هزینه‌های ثبت شده در تنخواه شعب'),
        ('کل اجاره ماهانه شعب', summary['total_rent'], 'مجموع اجاره مصوب شعبه ۱ و شعبه ۲'),
        ('کل حقوق پایه پرسنل', summary['total_base_salaries'], 'مجموع حقوق ثابت ماهانه همه پرسنل'),
        ('کل پورسانت و پاداش پرسنل', summary['total_commissions'], 'پورسانت قطعی فروش به انضمام پاداش پله‌ای'),
        ('کل بار مالی حقوق و دستمزد', summary['total_payroll'], 'حقوق پایه + پورسانت پرسنل'),
        ('سود خالص نهایی فروشگاه طهماسبی', summary['store_net_profit'], 'سود ناخالص منهای (هزینه‌ها + اجاره + دستمزدها)'),
        ('حاشیه سود خالص نهایی', f"{summary['profit_margin_percent']}%", 'نسبت سود خالص نهایی به فروش کل'),
        ('سهم فروش شعبه ۱ (اصلی)', summary['shop1_total'], 'فروش قطعی شعبه ۱'),
        ('سهم فروش شعبه ۲', summary['shop2_total'], 'فروش قطعی شعبه ۲'),
    ]

    for item, val, desc in rows:
        ws.append([item, val, desc])

    # استایل‌دهی ردیف‌ها
    for r in range(4, len(rows) + 4):
        ws.cell(row=r, column=1).font = Font(name="Tahoma", size=9, bold=True)
        ws.cell(row=r, column=2).font = Font(name="Tahoma", size=9)
        ws.cell(row=r, column=3).font = Font(name="Tahoma", size=9, italic=True, color="64748B")
        ws.row_dimensions[r].height = 20

    # هایلایت ردیف سود خالص
    net_profit_row = 19
    for col_idx in range(1, 4):
        c = ws.cell(row=net_profit_row, column=col_idx)
        c.fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        c.font = Font(name="Tahoma", size=10, bold=True, color="166534")

    ws.column_dimensions['A'].width = 32
    ws.column_dimensions['B'].width = 24
    ws.column_dimensions['C'].width = 45

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    filename = f"Tahmasebi_Monthly_Financial_{month_name}_{year}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@finance_bp.route('/admin/collective-commissions')
@finance_bp.route('/admin/collective_commissions')
def collective_commissions_view():
    """
    سیستم پورسانت کلی مدیریت:
    محاسبه ۲٪ از کل فاکتورهای فروش و تسهیم مساوی آن بین ۴ فروشنده منتخب:
    خانم نقدی، خانم امیریان (امیری)، خانم حاجیلو، خانم بیدریغ
    این بخش کاملاً مستقل از محاسبات فاکتور و پورسانت‌های فردی پرسنل است.
    """
    if 'user_id' not in session:
        return redirect(url_for('login'))

    user_role = session.get('role')
    can_manage_inv = session.get('can_manage_inventory', False)
    if user_role != 'admin' and not can_manage_inv:
        flash('دسترسی به سیستم پورسانت کلی فقط برای مدیریت کل و مدیران مالی مجاز است.', 'warning')
        return redirect(url_for('seller_dashboard'))

    now_j = jdatetime.datetime.now()
    selected_year = request.args.get('year', default=now_j.year, type=int)
    selected_month = request.args.get('month', default=now_j.month, type=int)
    selected_shop = request.args.get('shop_id', default=0, type=int)
    selected_seller = request.args.get('seller_id', default=0, type=int)
    search_query = request.args.get('search', '').strip()

    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all() if tenant_id else Shop.query.all()
    tenant_shop_ids = [s.id for s in shops] if shops else [1, 2]

    # ۴ فروشنده منتخب و ذینفع طبق دستور کاربر
    core_targets = [
        {'id': 2, 'username': 'naqdi', 'name': 'خانم نقدی', 'role_tag': 'فروشنده ارشد'},
        {'id': 3, 'username': 'amiri', 'name': 'خانم امیریان (امیری)', 'role_tag': 'فروشنده ارشد'},
        {'id': 5, 'username': 'hajilou', 'name': 'خانم حاجیلو', 'role_tag': 'فروشنده ارشد'},
        {'id': 4, 'username': 'bidrigh', 'name': 'خانم بیدریغ', 'role_tag': 'فروشنده ارشد'},
    ]
    core_ids = {t['id'] for t in core_targets}

    # دریافت سال‌های موجود در دیتابیس
    years_query = db.session.query(Invoice.shamsi_year).filter(
        Invoice.shamsi_year.isnot(None)
    ).distinct().order_by(Invoice.shamsi_year.desc()).all()
    available_years = [y[0] for y in years_query if y[0]]
    if now_j.year not in available_years:
        available_years.insert(0, now_j.year)

    # کوئری پایه فاکتورهای قطعی فروش
    query = Invoice.query.options(
        joinedload(Invoice.seller),
        joinedload(Invoice.shop)
    ).filter(
        Invoice.status == 'final',
        Invoice.invoice_type == 'sale'
    )

    if tenant_shop_ids:
        query = query.filter(Invoice.shop_id.in_(tenant_shop_ids))

    if selected_year:
        query = query.filter(Invoice.shamsi_year == selected_year)

    if selected_month and selected_month > 0:
        query = query.filter(Invoice.shamsi_month == selected_month)

    if selected_shop and selected_shop > 0:
        query = query.filter(Invoice.shop_id == selected_shop)

    if selected_seller and selected_seller > 0:
        query = query.filter(Invoice.seller_id == selected_seller)

    if search_query:
        query = query.filter(
            or_(
                Invoice.invoice_number.ilike(f'%{search_query}%'),
                Invoice.customer_name.ilike(f'%{search_query}%')
            )
        )

    invoices = query.order_by(Invoice.created_at.desc(), Invoice.id.desc()).all()

    # محاسبات فاکتور به فاکتور
    invoice_rows = []
    seller_stats = {}
    total_sales_amount = 0
    total_pool_2pct = 0

    for inv in invoices:
        amount = inv.total_amount or 0
        pool_2 = int(round(amount * 0.02))
        share_each = int(round(pool_2 / 4.0))

        total_sales_amount += amount
        total_pool_2pct += pool_2

        s_id = inv.seller_id
        s_name = inv.seller.full_name if inv.seller else 'نامشخص'
        if s_id not in seller_stats:
            seller_stats[s_id] = {
                'id': s_id,
                'name': s_name,
                'count': 0,
                'sales': 0,
                'pool': 0,
                'is_core': s_id in core_ids
            }
        seller_stats[s_id]['count'] += 1
        seller_stats[s_id]['sales'] += amount
        seller_stats[s_id]['pool'] += pool_2

        invoice_rows.append({
            'id': inv.id,
            'invoice_number': inv.invoice_number,
            'shamsi_date_time': inv.shamsi_date_time or '',
            'customer_name': inv.customer_name or 'مشتری آزاد',
            'seller_name': s_name,
            'shop_name': inv.shop.name if inv.shop else 'شعبه نامشخص',
            'total_amount': amount,
            'pool_2pct': pool_2,
            'share_each': share_each
        })

    # سهم مساوی هر یک از ۴ نفر
    share_per_seller = int(round(total_pool_2pct / 4.0)) if total_pool_2pct > 0 else 0

    # کارت‌های ۴ فروشنده ذینفع
    beneficiary_cards = []
    for ct in core_targets:
        uid = ct['id']
        stats = seller_stats.get(uid, {'count': 0, 'sales': 0, 'pool': 0})
        beneficiary_cards.append({
            'id': uid,
            'name': ct['name'],
            'role_tag': ct['role_tag'],
            'earned_commission': share_per_seller,
            'own_invoices_count': stats['count'],
            'own_sales_amount': stats['sales'],
            'own_pool_generated': stats['pool']
        })

    # لیست مشارکت تمام فروشندگان برای جدول تحلیلی
    contribution_rows = []
    for s_id, s_data in sorted(seller_stats.items(), key=lambda x: x[1]['sales'], reverse=True):
        contribution_rows.append({
            'seller_id': s_id,
            'seller_name': s_data['name'],
            'invoices_count': s_data['count'],
            'sales_amount': s_data['sales'],
            'pool_generated': s_data['pool'],
            'is_core': s_data['is_core']
        })

    # لیست همه فروشندگان برای منوی کشویی فیلتر
    all_sellers = User.query.filter(User.role.in_(['seller', 'admin'])).order_by(User.full_name).all()

    return render_template(
        'collective_commissions.html',
        selected_year=selected_year,
        selected_month=selected_month,
        selected_shop=selected_shop,
        selected_seller=selected_seller,
        search_query=search_query,
        available_years=available_years,
        months=PERSIAN_MONTHS,
        shops=shops,
        all_sellers=all_sellers,
        total_invoices_count=len(invoices),
        total_sales_amount=total_sales_amount,
        total_pool_2pct=total_pool_2pct,
        share_per_seller=share_per_seller,
        beneficiary_cards=beneficiary_cards,
        contribution_rows=contribution_rows,
        invoice_rows=invoice_rows
    )


@finance_bp.route('/admin/export/collective-commissions-excel')
@finance_bp.route('/admin/export/collective_commissions_excel')
def export_collective_commissions_excel():
    """خروجی جامع اکسل از سیستم پورسانت کلی (۲٪ فاکتورها تقسیم بر ۴ فروشنده)"""
    if 'user_id' not in session:
        return redirect(url_for('login'))

    user_role = session.get('role')
    can_manage_inv = session.get('can_manage_inventory', False)
    if user_role != 'admin' and not can_manage_inv:
        flash('دسترسی غیرمجاز.', 'warning')
        return redirect(url_for('seller_dashboard'))

    now_j = jdatetime.datetime.now()
    selected_year = request.args.get('year', default=now_j.year, type=int)
    selected_month = request.args.get('month', default=now_j.month, type=int)
    selected_shop = request.args.get('shop_id', default=0, type=int)
    selected_seller = request.args.get('seller_id', default=0, type=int)
    search_query = request.args.get('search', '').strip()

    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all() if tenant_id else Shop.query.all()
    tenant_shop_ids = [s.id for s in shops] if shops else [1, 2]

    query = Invoice.query.options(
        joinedload(Invoice.seller),
        joinedload(Invoice.shop)
    ).filter(
        Invoice.status == 'final',
        Invoice.invoice_type == 'sale'
    )

    if tenant_shop_ids:
        query = query.filter(Invoice.shop_id.in_(tenant_shop_ids))
    if selected_year:
        query = query.filter(Invoice.shamsi_year == selected_year)
    if selected_month and selected_month > 0:
        query = query.filter(Invoice.shamsi_month == selected_month)
    if selected_shop and selected_shop > 0:
        query = query.filter(Invoice.shop_id == selected_shop)
    if selected_seller and selected_seller > 0:
        query = query.filter(Invoice.seller_id == selected_seller)
    if search_query:
        query = query.filter(
            or_(
                Invoice.invoice_number.ilike(f'%{search_query}%'),
                Invoice.customer_name.ilike(f'%{search_query}%')
            )
        )

    invoices = query.order_by(Invoice.created_at.desc(), Invoice.id.desc()).all()

    total_sales = sum(inv.total_amount or 0 for inv in invoices)
    total_pool = sum(int(round((inv.total_amount or 0) * 0.02)) for inv in invoices)
    share_each = int(round(total_pool / 4.0)) if total_pool > 0 else 0

    wb = openpyxl.Workbook()

    # Sheet 1: خلاصه پورسانت کلی ۴ نفر
    ws1 = wb.active
    ws1.title = "خلاصه پورسانت کلی"
    ws1.views.sheetView[0].rightToLeft = True

    header_font = openpyxl.styles.Font(name='Tahoma', size=11, bold=True, color='FFFFFF')
    header_fill = openpyxl.styles.PatternFill(start_color='1F2937', end_color='1F2937', fill_type='solid')
    amber_fill = openpyxl.styles.PatternFill(start_color='D97706', end_color='D97706', fill_type='solid')
    green_fill = openpyxl.styles.PatternFill(start_color='059669', end_color='059669', fill_type='solid')
    center_align = openpyxl.styles.Alignment(horizontal='center', vertical='center')
    right_align = openpyxl.styles.Alignment(horizontal='right', vertical='center')

    month_lbl = PERSIAN_MONTHS.get(selected_month, 'کل سال') if selected_month > 0 else 'کل سال'
    title_cell = ws1.cell(row=1, column=1, value=f"گزارش رسمی سیستم پورسانت کلی فروشگاه‌های طهماسبی - سال {selected_year} ({month_lbl})")
    title_cell.font = openpyxl.styles.Font(name='Tahoma', size=14, bold=True, color='1E3A8A')
    ws1.merge_cells("A1:E1")

    ws1.cell(row=3, column=1, value="شاخص کلیدی").font = header_font
    ws1.cell(row=3, column=1).fill = header_fill
    ws1.cell(row=3, column=2, value="مقدار").font = header_font
    ws1.cell(row=3, column=2).fill = header_fill

    kpis = [
        ("تعداد کل فاکتورهای محاسبه‌شده", f"{len(invoices)} فاکتور"),
        ("مجموع مبلغ کل فاکتورها (فروش)", f"{total_sales:,} تومان"),
        ("نرخ پورسانت کلی استخر", "۲ درصد (۲٪)"),
        ("مجموع استخر پورسانت کلی (۲٪ فروش)", f"{total_pool:,} تومان"),
        ("تعداد فروشندگان ذینفع", "۴ نفر (نقدی، امیریان، حاجیلو، بیدریغ)"),
        ("سهم هر یک از ۴ فروشنده (تقسیم بر ۴)", f"{share_each:,} تومان"),
    ]
    for r_idx, (k, v) in enumerate(kpis, start=4):
        ws1.cell(row=r_idx, column=1, value=k).alignment = right_align
        ws1.cell(row=r_idx, column=2, value=v).alignment = center_align

    # Table of 4 sellers
    ws1.cell(row=12, column=1, value="نام فروشنده ذینفع").font = header_font
    ws1.cell(row=12, column=1).fill = amber_fill
    ws1.cell(row=12, column=2, value="درصد سهم از استخر").font = header_font
    ws1.cell(row=12, column=2).fill = amber_fill
    ws1.cell(row=12, column=3, value="سهم دریافتی (تومان)").font = header_font
    ws1.cell(row=12, column=3).fill = green_fill

    core_names = [
        "خانم نقدی",
        "خانم امیریان (امیری)",
        "خانم حاجیلو",
        "خانم بیدریغ"
    ]
    for r_idx, s_name in enumerate(core_names, start=13):
        ws1.cell(row=r_idx, column=1, value=s_name).alignment = right_align
        ws1.cell(row=r_idx, column=2, value="۲۵٪ (معادل ۰.۵٪ فاکتورها)").alignment = center_align
        ws1.cell(row=r_idx, column=3, value=f"{share_each:,} تومان").alignment = center_align

    # Sheet 2: ریز فاکتورها
    ws2 = wb.create_sheet(title="ریز محاسبات فاکتورها")
    ws2.views.sheetView[0].rightToLeft = True

    cols = [
        ("ردیف", 8),
        ("شماره فاکتور", 18),
        ("تاریخ و زمان شمسی", 20),
        ("مشتری", 22),
        ("صادرکننده فاکتور", 20),
        ("شعبه", 16),
        ("مبلغ فاکتور (تومان)", 20),
        ("پورسانت ۲٪ فاکتور (تومان)", 22),
        ("سهم خانم نقدی", 18),
        ("سهم خانم امیریان", 18),
        ("سهم خانم حاجیلو", 18),
        ("سهم خانم بیدریغ", 18),
    ]

    for col_idx, (col_name, col_width) in enumerate(cols, start=1):
        cell = ws2.cell(row=1, column=col_idx, value=col_name)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center_align
        ws2.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = col_width

    for r_idx, inv in enumerate(invoices, start=2):
        amt = inv.total_amount or 0
        p_2 = int(round(amt * 0.02))
        s_each = int(round(p_2 / 4.0))

        ws2.cell(row=r_idx, column=1, value=r_idx - 1).alignment = center_align
        ws2.cell(row=r_idx, column=2, value=inv.invoice_number).alignment = center_align
        ws2.cell(row=r_idx, column=3, value=inv.shamsi_date_time or '').alignment = center_align
        ws2.cell(row=r_idx, column=4, value=inv.customer_name or 'مشتری آزاد').alignment = right_align
        ws2.cell(row=r_idx, column=5, value=inv.seller.full_name if inv.seller else 'نامشخص').alignment = right_align
        ws2.cell(row=r_idx, column=6, value=inv.shop.name if inv.shop else 'شعبه نامشخص').alignment = center_align
        ws2.cell(row=r_idx, column=7, value=amt).number_format = '#,##0'
        ws2.cell(row=r_idx, column=8, value=p_2).number_format = '#,##0'
        ws2.cell(row=r_idx, column=9, value=s_each).number_format = '#,##0'
        ws2.cell(row=r_idx, column=10, value=s_each).number_format = '#,##0'
        ws2.cell(row=r_idx, column=11, value=s_each).number_format = '#,##0'
        ws2.cell(row=r_idx, column=12, value=s_each).number_format = '#,##0'

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"collective_commissions_{selected_year}_{selected_month}.xlsx"
    return send_file(
        output,
        download_name=filename,
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


@finance_bp.route('/admin/commission/<int:user_id>', methods=['POST'])
def update_commission(user_id):
    if not has_vanity_production_access():
        return redirect(url_for('login'))
    user = User.query.get_or_404(user_id)
    month = request.form.get('month', 1)
    comm_raw = request.form.get('commission_rate', '0.0')
    try:
        rate = float(comm_raw) if (comm_raw is not None and str(comm_raw).strip() != '') else 0.0
        if 0.0 <= rate <= 10.0:
            user.commission_rate = round(rate, 2)
            db.session.commit()
            log_activity(f"تغییر درصد پایه {user.full_name} به {user.commission_rate}%", session.get('full_name'), "حقوق")
            flash(f'درصد پایه {user.full_name} به {user.commission_rate}% تغییر یافت.', 'success')
    except Exception as e:
        flash(f'خطا در تغییر درصد پورسانت: {e}', 'error')
    return redirect(url_for('admin_dashboard', month=month))


