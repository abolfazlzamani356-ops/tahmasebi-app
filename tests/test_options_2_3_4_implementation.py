# -*- coding: utf-8 -*-
import os
import pytest
from flask import url_for

@pytest.mark.unit
def test_all_blueprints_registered(flask_app):
    """تست ثبت کلیه بلوپرینت‌های استاندارد (گزینه ۲)"""
    expected_blueprints = {'core', 'pos', 'inventory', 'workshop', 'finance', 'ai', 'analytics'}
    registered_blueprints = set(flask_app.blueprints.keys())
    for bp in expected_blueprints:
        assert bp in registered_blueprints, f"Blueprint {bp} is missing from flask_app"


@pytest.mark.unit
def test_endpoint_aliasing_and_url_for(flask_app):
    """تست حفظ ۱۰۰٪ سازگاری Endpoint Alias برای توابع url_for"""
    with flask_app.test_request_context():
        # تست Endpoint های POS
        assert url_for('pos_v2_view') == '/pos'
        assert url_for('pos.pos_v2_view') == '/pos'
        assert url_for('edit_invoice', invoice_id=10) == '/invoice/edit/10'
        assert url_for('pos.edit_invoice', invoice_id=10) == '/invoice/edit/10'

        # تست Endpoint های Admin و Core
        assert url_for('admin_dashboard') == '/admin_dashboard'
        assert url_for('core.admin_dashboard') == '/admin_dashboard'
        assert url_for('login') == '/login'
        assert url_for('core.login') == '/login'

        # تست Endpoint های BI Analytics
        assert url_for('admin_bi_dashboard') in ['/admin/bi-dashboard', '/admin/bi']
        assert url_for('analytics.admin_bi_dashboard') in ['/admin/bi-dashboard', '/admin/bi']


@pytest.mark.integration
def test_navigation_active_pills_across_blueprints(admin_client):
    """تست حفظ کلاس اکتیو در نوبار برای روت‌های تفکیک‌شده به بلوپرینت‌ها"""
    # 1. صفحه انبارداری
    resp_inv = admin_client.get('/inventory')
    assert resp_inv.status_code == 200
    html_inv = resp_inv.get_data(as_text=True)
    assert 'class="nav-pill active"' in html_inv or 'class="nav-pill  active"' in html_inv
    assert '<span>📦</span> انبارداری' in html_inv

    # 2. داشبورد هوش تجاری
    resp_bi = admin_client.get('/admin/bi-dashboard')
    assert resp_bi.status_code == 200
    html_bi = resp_bi.get_data(as_text=True)
    assert 'class="nav-pill active"' in html_bi
    assert '<span>📈</span> هوش تجاری (BI)' in html_bi


@pytest.mark.integration
def test_htmx_local_assets_served(client):
    """تست تحویل محلی کتابخانه HTMX و فایل GZIP بدون وابستگی به اینترنت خارجی (گزینه ۳)"""
    # فایل JS محلی
    resp = client.get('/static/libs/htmx/htmx.min.js')
    assert resp.status_code == 200
    assert len(resp.data) > 10000
    assert b"htmx" in resp.data

    # فایل فشرده GZIP
    js_gz_path = os.path.join('static', 'libs', 'htmx', 'htmx.min.js.gz')
    assert os.path.exists(js_gz_path)


@pytest.mark.integration
def test_base_html_contains_htmx_and_mobile_responsive(client):
    """تست تزریق HTMX و استایل‌های لمسی موبایل در ساختار قالب (گزینه ۳)"""
    resp = client.get('/login')
    html = resp.get_data(as_text=True)
    # وجود تگ اسکریپت محلی HTMX
    assert "libs/htmx/htmx.min.js" in html
    # وجود استایل‌های واکنش‌گرا و لمسی موبایل
    assert "htmx-indicator" in html
    assert "table-responsive-touch" in html
    assert "touch-action-btn" in html


@pytest.mark.integration
def test_shop_and_workshop_touch_responsive_classes(admin_client):
    """تست وجود کلاس‌های لمسی و اسکرول روان در صفحات سالن فروشگاه و کارگاه (گزینه ۳)"""
    resp_inv = admin_client.get('/inventory')
    assert resp_inv.status_code == 200
    html_inv = resp_inv.get_data(as_text=True)
    assert "table-responsive-touch" in html_inv

    resp_ws = admin_client.get('/workshop_orders')
    assert resp_ws.status_code == 200
    html_ws = resp_ws.get_data(as_text=True)
    assert "table-responsive-touch" in html_ws
    assert "touch-action-btn" in html_ws


@pytest.mark.integration
def test_bi_dashboard_route_security(client, seller_client, admin_client):
    """تست دسترسی امنیتی به داشبورد تحلیلی هوش تجاری (گزینه ۴)"""
    # کاربر مهمان باید به صفحه لاگین هدایت شود
    resp_anon = client.get('/admin/bi-dashboard', follow_redirects=False)
    assert resp_anon.status_code == 302
    assert '/login' in resp_anon.headers.get('Location', '')

    # کاربر ادمین باید دسترسی کامل ۲۰۰ با لود ویجت‌ها داشته باشد
    resp_admin = admin_client.get('/admin/bi-dashboard')
    assert resp_admin.status_code == 200
    html = resp_admin.get_data(as_text=True)
    assert "مرکز تحلیل هوش تجاری و تصمیم‌گیری مدیریتی" in html
    assert "biSalesProfitTrendChart" in html
    assert "biBrandShareDonutChart" in html
    assert "biWorkshopOrdersChart" in html
    assert "biChequesStatusDonutChart" in html


@pytest.mark.integration
def test_bi_analytics_api_comprehensive_payload(admin_client):
    """تست جامع داده‌های API هوش تجاری با پوشش ۴ بعد درخواستی (گزینه ۴)"""
    resp = admin_client.get('/api/admin/bi_analytics?year=1404&month=8')
    assert resp.status_code == 200
    assert resp.is_json
    data = resp.get_json()

    # سازگاری کامل رگرسیونی آرایه ۳۱ روزه
    assert 'branch_comparison' in data
    assert len(data['branch_comparison']) == 31
    for day_stat in data['branch_comparison']:
        assert 'day' in day_stat
        assert 'shop1_sales' in day_stat
        assert 'shop2_sales' in day_stat
        assert 'shop1_profit' in day_stat
        assert 'shop2_profit' in day_stat

    # ۱. روند فروش و سود
    assert 'branch_comparison_data' in data
    assert 'b1_daily_sales' in data['branch_comparison_data']
    assert 'b2_daily_sales' in data['branch_comparison_data']

    # ۲. سهم بازار و مارجین برندها
    assert 'top_brands' in data
    assert isinstance(data['top_brands'], list)

    # ۳. آمار تولید و سفارشات کارگاه
    assert 'workshop_stats' in data
    ws = data['workshop_stats']
    assert 'status_counts' in ws
    assert 'active_count' in ws
    assert 'active_value' in ws

    # ۴. تحلیل چک‌ها و بدهکاران
    assert 'cheques_stats' in data
    cs = data['cheques_stats']
    assert 'status_breakdown' in cs
    assert 'maturity_buckets' in cs

    assert 'debtors_stats' in data
    assert isinstance(data['debtors_stats'], list)


@pytest.mark.integration
def test_bi_analytics_full_year_edge_case(admin_client):
    """تست فیلتر سالانه month=0 برای پشتیبانی ۱۲ ماه و عدم بروز خطای تقسیم بر صفر"""
    resp = admin_client.get('/api/admin/bi_analytics?year=1404&month=0')
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['success'] is True
    assert len(data['branch_comparison_data']['daily_labels']) == 12
    assert len(data['branch_comparison_data']['b1_daily_sales']) == 12
    bs = data['store_balance_sheet']
    assert 'gross_margin_percent' in bs
    assert 'net_margin_percent' in bs
