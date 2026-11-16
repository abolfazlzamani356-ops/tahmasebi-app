# -*- coding: utf-8 -*-
with open('app_monolith_backup.py', encoding='utf-8') as f:
    raw_lines = f.readlines()

# Lines 1 to 610: imports, db config, pragmas, initialize_database, and calling initialize_database
part1 = ''.join(raw_lines[:610])

# Error handlers: lines 611 to 650 (excluding route /favicon.ico which is in core_bp)
error_handlers = """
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
    return \"\"\"
    <div style="font-family: Tahoma, sans-serif; direction: rtl; text-align: center; padding: 50px;">
        <h2 style="color: #e11d48;">یک خطای موقت در سیستم رخ داده است</h2>
        <p style="color: #475569;">اطلاعات شما محفوظ است. لطفاً چند لحظه بعد صفحه را بازبینی فرمایید یا به صفحه اصلی بازگردید.</p>
        <a href="/" style="display: inline-block; margin-top: 15px; padding: 10px 20px; background: #0f172a; color: white; text-decoration: none; border-radius: 8px;">بازگشت به صفحه اصلی</a>
    </div>
    \"\"\", 500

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
"""

part2 = """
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
"""

full_app_code = part1 + error_handlers + part2

with open('app.py', 'w', encoding='utf-8') as f:
    f.write(full_app_code)

print("Generated modular app.py successfully! Total lines:", len(full_app_code.splitlines()))
