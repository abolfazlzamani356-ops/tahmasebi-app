from flask import Blueprint, render_template, request, jsonify, redirect, url_for
from sqlalchemy.orm import selectinload
from sqlalchemy import func
import jdatetime
from datetime import datetime

from blueprints.common import (
    db, has_vanity_production_access, is_admin, get_current_tenant_id,
    Shop, Invoice, ProductCatalog, InventoryItem, Expense, Settings,
    User, CustomWorkshopOrder, Cheque, Customer, VanityProductionLog,
    VanityCabinetModel, calculate_seller_exact_stats
)

analytics_bp = Blueprint('analytics', __name__)

@analytics_bp.route('/admin/bi-dashboard')
@analytics_bp.route('/admin/bi')
def admin_bi_dashboard():
    """نمای داشبورد تعاملی هوش تجاری و تصمیم‌گیری استراتژیک مدیریت (Option 4)"""
    if not is_admin() and not has_vanity_production_access():
        return redirect(url_for('login'))

    now_j = jdatetime.datetime.now()
    selected_year = request.args.get('year', default=now_j.year, type=int)
    selected_month = request.args.get('month', default=now_j.month, type=int)
    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()

    return render_template(
        'bi_dashboard.html',
        selected_year=selected_year,
        selected_month=selected_month,
        shops=shops
    )


@analytics_bp.route('/api/admin/bi_analytics')
def api_admin_bi_analytics():
    """ارسال داده‌های جامع هوش تجاری شامل روند فروش و سود، برندها، کارگاه، چک‌ها و بدهکاران"""
    if not has_vanity_production_access():
        return jsonify({'error': 'Unauthorized'}), 401

    now_j = jdatetime.datetime.now()
    selected_month = request.args.get('month', default=now_j.month, type=int)
    selected_year = request.args.get('year', default=now_j.year, type=int)
    shop_filter = request.args.get('shop_id', default='all')
    tenant_id = get_current_tenant_id()
    shops = Shop.query.filter_by(tenant_id=tenant_id).all()
    
    tenant_shop_ids = [s.id for s in shops] or [1, 2]
    if shop_filter != 'all':
        try:
            s_id = int(shop_filter)
            if s_id in tenant_shop_ids:
                tenant_shop_ids = [s_id]
        except Exception:
            pass

    # ۱. فیلتر فاکتورها (پشتیبانی از کل سال یا ماه خاص)
    inv_query = Invoice.query.options(
        selectinload(Invoice.cheques),
        selectinload(Invoice.items)
    ).filter(
        Invoice.shop_id.in_(tenant_shop_ids),
        Invoice.shamsi_year == selected_year,
        Invoice.status == 'final'
    )
    if selected_month > 0:
        inv_query = inv_query.filter(Invoice.shamsi_month == selected_month)

    month_invoices = inv_query.all()

    # روزهای ماه یا ماه‌های سال برای برچسب‌های نمودار
    if selected_month > 0:
        days_in_month = 31 if selected_month <= 6 else (30 if selected_month <= 11 else 29)
        daily_labels = [str(d) for d in range(1, days_in_month + 1)]
        b1_daily_sales = [0] * days_in_month
        b2_daily_sales = [0] * days_in_month
        b1_daily_profit = [0] * days_in_month
        b2_daily_profit = [0] * days_in_month
    else:
        daily_labels = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']
        b1_daily_sales = [0] * 12
        b2_daily_sales = [0] * 12
        b1_daily_profit = [0] * 12
        b2_daily_profit = [0] * 12

    catalog_brands_map = {c.name.strip(): (c.brand or '').strip() for c in ProductCatalog.query.all() if c.brand}
    inv_brands_map = {i.id: (i.brand or '').strip() for i in InventoryItem.query.all() if i.brand}
    brand_dict = {}
    known_brand_keys = ['آس', 'اخوان', 'استیل البرز', 'قهرمان', 'فونیکس', 'داتیس', 'بیمکث', 'ایلیا استیل', 'کسری', 'زرشام', 'گاتریا', 'نگین الماس', 'میلان', 'روژن']

    for inv in month_invoices:
        inv_amt = inv.total_amount or 0
        profit_amt = inv.real_profit or 0

        if selected_month > 0:
            day = getattr(inv, 'shamsi_day', 1) or 1
            idx = min(max(day - 1, 0), len(daily_labels) - 1)
        else:
            m = getattr(inv, 'shamsi_month', 1) or 1
            idx = min(max(m - 1, 0), 11)

        if inv.invoice_type == 'sale':
            if inv.shop_id == 2:
                b2_daily_sales[idx] += inv_amt
                b2_daily_profit[idx] += profit_amt
            else:
                b1_daily_sales[idx] += inv_amt
                b1_daily_profit[idx] += profit_amt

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
                    br = 'سفارشی / کارگاه' if getattr(it, 'is_custom', False) else 'سایر برندها'
                if br not in brand_dict:
                    brand_dict[br] = {'brand': br, 'sales': 0, 'profit': 0, 'qty': 0}
                brand_dict[br]['sales'] += (it.total_price or 0)
                brand_dict[br]['profit'] += (it.row_profit or 0)
                brand_dict[br]['qty'] += (it.quantity or 1)

        elif inv.invoice_type == 'return':
            if inv.shop_id == 2:
                b2_daily_sales[idx] -= inv_amt
                b2_daily_profit[idx] -= profit_amt
            else:
                b1_daily_sales[idx] -= inv_amt
                b1_daily_profit[idx] -= profit_amt

    # ۲. فروش تعهدی و سود
    gross_sales = sum((inv.total_amount or 0) for inv in month_invoices if inv.invoice_type == 'sale')
    returns_amount = sum((inv.total_amount or 0) for inv in month_invoices if inv.invoice_type == 'return')
    net_sales = max(0, gross_sales - returns_amount)

    cogs_sales = sum((inv.actual_buy_cost or 0) for inv in month_invoices if inv.invoice_type == 'sale')
    cogs_returns = sum((inv.actual_buy_cost or 0) for inv in month_invoices if inv.invoice_type == 'return')
    total_cogs = max(0, cogs_sales - cogs_returns)
    gross_profit = net_sales - total_cogs

    shop1_total = sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'sale') - sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'return')
    shop2_total = sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'sale') - sum((inv.total_amount or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'return')
    shop1_profit = sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'sale') - sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id != 2 and inv.invoice_type == 'return')
    shop2_profit = sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'sale') - sum((inv.real_profit or 0) for inv in month_invoices if inv.shop_id == 2 and inv.invoice_type == 'return')

    top_brands = sorted(brand_dict.values(), key=lambda x: x['sales'], reverse=True)
    for b in top_brands:
        b['profit_margin'] = round((b['profit'] / b['sales'] * 100), 1) if b['sales'] > 0 else 0

    # ۳. هزینه‌ها و حقوق
    exp_q = Expense.query.filter(Expense.shop_id.in_(tenant_shop_ids), Expense.shamsi_year == selected_year)
    if selected_month > 0:
        exp_q = exp_q.filter(Expense.shamsi_month == selected_month)
    expenses = exp_q.all()
    total_expenses = sum(e.amount for e in expenses)
    total_rent = sum(s.rent_amount or 0 for s in shops)

    all_staff = User.query.filter_by(tenant_id=tenant_id, is_active=True).all()
    total_base_salaries = sum(u.base_salary or 0 for u in all_staff if u.role != 'admin')
    settings = Settings.query.filter_by(tenant_id=tenant_id).first() or Settings.query.first()
    sellers = User.query.filter(User.tenant_id == tenant_id, User.role.in_(['seller', 'cashier']), User.is_active == True).all()
    total_commissions = 0
    sellers_scorecards = []
    for s in sellers:
        calc_month = selected_month if selected_month > 0 else now_j.month
        s_stats = calculate_seller_exact_stats(s.id, selected_year, calc_month, s.commission_rate, settings, user=s)
        total_commissions += s_stats.get('settled_commission', 0)
        sellers_scorecards.append({
            'seller_id': s.id,
            'name': s.full_name,
            'role': s.role,
            'stats': s_stats
        })

    total_payroll = total_base_salaries + total_commissions
    total_operating_expenses = total_expenses + total_rent + total_payroll
    net_profit = gross_profit - total_operating_expenses
    gross_margin_percent = round((gross_profit / net_sales * 100), 1) if net_sales > 0 else 0
    net_margin_percent = round((net_profit / net_sales * 100), 1) if net_sales > 0 else 0

    # ۴. گردش وجوه نقد
    paid_pos_total = sum((inv.paid_pos or 0) for inv in month_invoices if inv.invoice_type == 'sale') - sum((inv.paid_pos or 0) for inv in month_invoices if inv.invoice_type == 'return')
    paid_card_total = sum((inv.paid_card or 0) for inv in month_invoices if inv.invoice_type == 'sale') - sum((inv.paid_card or 0) for inv in month_invoices if inv.invoice_type == 'return')
    paid_cash_total = sum((inv.paid_cash or 0) for inv in month_invoices if inv.invoice_type == 'sale') - sum((inv.paid_cash or 0) for inv in month_invoices if inv.invoice_type == 'return')

    def get_inv_cheques(inv):
        chk_sum = sum(chk.amount for chk in inv.cheques if chk.status in ['passed', 'pending', 'assigned'])
        if chk_sum == 0 and (inv.paid_cheque or 0) > 0:
            return inv.paid_cheque or 0
        return chk_sum

    cheques_sales = sum(get_inv_cheques(inv) for inv in month_invoices if inv.invoice_type == 'sale')
    cheques_returns = sum(get_inv_cheques(inv) for inv in month_invoices if inv.invoice_type == 'return')
    cheques_total = max(0, cheques_sales - cheques_returns)

    def get_inv_immediate(inv):
        parts = (inv.paid_pos or 0) + (inv.paid_card or 0) + (inv.paid_cash or 0)
        return max(parts, inv.paid_amount or 0)

    imm_sales = sum(get_inv_immediate(inv) for inv in month_invoices if inv.invoice_type == 'sale')
    imm_returns = sum(get_inv_immediate(inv) for inv in month_invoices if inv.invoice_type == 'return')
    collected_immediate = max(0, imm_sales - imm_returns)

    def get_inv_credit(inv):
        imm = get_inv_immediate(inv)
        chk = get_inv_cheques(inv)
        rem = inv.remaining_balance or 0
        if rem > 0:
            return rem
        return max(0, (inv.total_amount or 0) - (imm + chk))

    credit_sales = sum(get_inv_credit(inv) for inv in month_invoices if inv.invoice_type == 'sale')
    credit_returns = sum(get_inv_credit(inv) for inv in month_invoices if inv.invoice_type == 'return')
    pending_credit = max(0, credit_sales - credit_returns)

    reconciled_total = collected_immediate + cheques_total + pending_credit
    reconciliation_diff = net_sales - reconciled_total

    store_balance_sheet_data = {
        'gross_sales': gross_sales,
        'returns_amount': returns_amount,
        'net_sales': net_sales,
        'cogs': total_cogs,
        'gross_profit': gross_profit,
        'gross_margin_percent': gross_margin_percent,
        'operating_expenses': total_expenses,
        'expenses': total_expenses,
        'rent': total_rent,
        'payroll': total_payroll,
        'base_salaries': total_base_salaries,
        'commissions': total_commissions,
        'total_operating_expenses': total_operating_expenses,
        'net_profit': net_profit,
        'net_margin_percent': net_margin_percent,
        'collected_immediate': collected_immediate,
        'paid_pos': max(0, paid_pos_total),
        'paid_card': max(0, paid_card_total),
        'paid_cash': max(0, paid_cash_total),
        'cheques_total': cheques_total,
        'pending_credit': pending_credit,
        'reconciled_total': reconciled_total,
        'reconciliation_diff': reconciliation_diff
    }

    # ۵. آمار تولید و سفارشات کارگاه (Workshop Analytics)
    all_workshop_orders = CustomWorkshopOrder.query.filter(
        CustomWorkshopOrder.shop_id.in_(tenant_shop_ids)
    ).all()
    status_counts = {'pending': 0, 'approved': 0, 'in_production': 0, 'ready': 0, 'delivered': 0, 'cancelled': 0}
    active_count = 0
    active_value = 0
    total_deposit = 0
    for wo in all_workshop_orders:
        st = wo.status or 'pending'
        status_counts[st] = status_counts.get(st, 0) + 1
        if st in ['pending', 'approved', 'in_production', 'ready']:
            active_count += 1
            active_value += (getattr(wo, 'customer_price', 0) or getattr(wo, 'agreed_price', 0) or 0)
        total_deposit += (getattr(wo, 'prepaid_amount', 0) or getattr(wo, 'deposit_amount', 0) or 0)

    workshop_stats = {
        'total_orders': len(all_workshop_orders),
        'active_count': active_count,
        'active_value': active_value,
        'total_deposit': total_deposit,
        'status_counts': status_counts
    }

    # ۶. تحلیل وضعیت و سررسید چک‌ها (Cheques Analytics)
    all_cheques = Cheque.query.all()
    ch_status_breakdown = {'passed': 0, 'pending': 0, 'assigned': 0, 'bounced': 0}
    pending_cheques_count = 0
    today_j = jdatetime.date.today()

    maturity_buckets = {
        'overdue_count': 0, 'overdue_amount': 0,
        'next_7_days_count': 0, 'next_7_days_amount': 0,
        'next_30_days_count': 0, 'next_30_days_amount': 0,
        'future_count': 0, 'future_amount': 0
    }

    for ch in all_cheques:
        st = ch.status or 'pending'
        ch_status_breakdown[st] = ch_status_breakdown.get(st, 0) + 1
        amt = ch.amount or 0

        if st == 'pending':
            pending_cheques_count += 1
            due_date = getattr(ch, 'due_date', None)
            if due_date:
                try:
                    if isinstance(due_date, str):
                        parts = [int(p) for p in due_date.replace('-', '/').split('/') if p]
                        if len(parts) == 3:
                            ch_date = jdatetime.date(parts[0], parts[1], parts[2])
                        else:
                            ch_date = today_j
                    else:
                        ch_date = due_date

                    days_diff = (ch_date - today_j).days
                    if days_diff < 0:
                        maturity_buckets['overdue_count'] += 1
                        maturity_buckets['overdue_amount'] += amt
                    elif days_diff <= 7:
                        maturity_buckets['next_7_days_count'] += 1
                        maturity_buckets['next_7_days_amount'] += amt
                    elif days_diff <= 30:
                        maturity_buckets['next_30_days_count'] += 1
                        maturity_buckets['next_30_days_amount'] += amt
                    else:
                        maturity_buckets['future_count'] += 1
                        maturity_buckets['future_amount'] += amt
                except Exception:
                    maturity_buckets['next_30_days_count'] += 1
                    maturity_buckets['next_30_days_amount'] += amt
            else:
                maturity_buckets['next_30_days_count'] += 1
                maturity_buckets['next_30_days_amount'] += amt

    cheques_stats = {
        'total_cheques': len(all_cheques),
        'pending_count': pending_cheques_count,
        'status_breakdown': ch_status_breakdown,
        'maturity_buckets': maturity_buckets
    }

    # ۷. تحلیل بدهکاران و مانده حساب مشتریان (Debtors Analytics)
    all_customers = Customer.query.filter_by(tenant_id=tenant_id).all()
    debtors_list = []
    for c in all_customers:
        bal = getattr(c, 'balance', 0) or 0
        if bal > 0:
            debtors_list.append({
                'id': c.id,
                'name': c.name,
                'phone': c.phone,
                'balance': bal
            })
    debtors_list.sort(key=lambda x: x['balance'], reverse=True)

    branch_comparison_list = []
    if selected_month > 0:
        for d in range(1, 32):
            d_idx = d - 1
            branch_comparison_list.append({
                'day': d,
                'label': str(d),
                'shop1_sales': b1_daily_sales[d_idx] if d_idx < len(b1_daily_sales) else 0,
                'shop2_sales': b2_daily_sales[d_idx] if d_idx < len(b2_daily_sales) else 0,
                'shop1_profit': b1_daily_profit[d_idx] if d_idx < len(b1_daily_profit) else 0,
                'shop2_profit': b2_daily_profit[d_idx] if d_idx < len(b2_daily_profit) else 0
            })
    else:
        for idx, label in enumerate(daily_labels):
            branch_comparison_list.append({
                'day': idx + 1,
                'month': idx + 1,
                'label': label,
                'shop1_sales': b1_daily_sales[idx] if idx < len(b1_daily_sales) else 0,
                'shop2_sales': b2_daily_sales[idx] if idx < len(b2_daily_sales) else 0,
                'shop1_profit': b1_daily_profit[idx] if idx < len(b1_daily_profit) else 0,
                'shop2_profit': b2_daily_profit[idx] if idx < len(b2_daily_profit) else 0
            })

    return jsonify({
        'success': True,
        'year': selected_year,
        'month': selected_month,
        'branch_comparison': branch_comparison_list,
        'branch_comparison_data': {
            'shop1_total_sales': shop1_total,
            'shop2_total_sales': shop2_total,
            'shop1_gross_profit': shop1_profit,
            'shop2_gross_profit': shop2_profit,
            'daily_labels': daily_labels,
            'b1_daily_sales': b1_daily_sales,
            'b2_daily_sales': b2_daily_sales,
            'b1_daily_profit': b1_daily_profit,
            'b2_daily_profit': b2_daily_profit
        },
        'top_brands': top_brands,
        'brand_analytics': top_brands,
        'store_balance_sheet': store_balance_sheet_data,
        'balance_sheet': store_balance_sheet_data,
        'sellers_scorecards': sellers_scorecards,
        'workshop_stats': workshop_stats,
        'cheques_stats': cheques_stats,
        'debtors_stats': debtors_list
    })
