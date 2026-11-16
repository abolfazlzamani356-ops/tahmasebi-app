# -*- coding: utf-8 -*-
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response
from blueprints.common import *

ai_bp = Blueprint('ai', __name__)

@ai_bp.route('/api/ai/scan_invoice', methods=['POST'])
def api_scan_invoice():
    """اسکن و پردازش تصویر فاکتور با هوش مصنوعی و استخراج اقلام"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'error': 'unauthorized', 'message': 'لطفاً ابتدا وارد سیستم شوید.'}), 200

    image_bytes = None
    mime_type = 'image/jpeg'
    saved_filename = None

    # بررسی فایل آپلود شده
    file = request.files.get('invoice_image') or request.files.get('file') or request.files.get('paper_invoice_image')
    if file and file.filename:
        mime_type = file.content_type or 'image/jpeg'
        image_bytes = file.read()
        file.seek(0)
        saved_filename = save_paper_invoice_file(file)
    elif request.is_json or request.form.get('image_base64'):
        b64_data = request.json.get('image_base64', '') if request.is_json else request.form.get('image_base64', '')
        if b64_data:
            if ',' in b64_data:
                header, encoded = b64_data.split(',', 1)
                if 'png' in header:
                    mime_type = 'image/png'
                elif 'webp' in header:
                    mime_type = 'image/webp'
            else:
                encoded = b64_data
            image_bytes = base64.b64decode(encoded)
            ext = '.png' if 'png' in mime_type else '.jpg'
            now_str = jdatetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            saved_filename = f"paper_inv_{now_str}_{random.randint(1000, 9999)}{ext}"
            for d in [STATIC_INVOICES_DIR, INVOICES_DIR]:
                try:
                    os.makedirs(d, exist_ok=True)
                    with open(os.path.join(d, saved_filename), 'wb') as f:
                        f.write(image_bytes)
                except Exception as ex:
                    app.logger.warning(f"Failed to save base64 invoice to {d}: {ex}")

    if not image_bytes:
        return jsonify({'success': False, 'error': 'no_image', 'message': 'هیچ تصویری برای اسکن ارسال نشده است.'}), 400

    scan_result = ai_scan_paper_invoice(image_bytes, mime_type=mime_type)
    scan_result['saved_filename'] = saved_filename
    scan_result['image_url'] = url_for('serve_invoice_image', filename=saved_filename) if saved_filename else None

    if scan_result.get('success'):
        return jsonify(scan_result), 200
    else:
        status_code = 400 if scan_result.get('error') == 'no_api_key' else 200
        return jsonify(scan_result), status_code


@ai_bp.route('/api/ai/proxy/<path:subpath>', methods=['GET', 'POST', 'OPTIONS'])
def ai_external_proxy(subpath):
    """
    ریورس پروکسی اختصاصی هوش مصنوعی:
    این اندپوینت به سرورهای ایرانی (مثل لیارا) اجازه می‌دهد بدون فیلترینگ و بدون تحریم
    از طریق این سرور به گوگل متصل شوند.
    """
    from flask import Response
    if request.method == 'OPTIONS':
        resp = Response()
        resp.headers['Access-Control-Allow-Origin'] = '*'
        resp.headers['Access-Control-Allow-Headers'] = '*'
        resp.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
        return resp

    target_url = f"https://generativelanguage.googleapis.com/{subpath}"
    params = dict(request.args)
    headers = {
        'Content-Type': request.headers.get('Content-Type', 'application/json')
    }
    for h in ['x-goog-api-key', 'Authorization']:
        if h in request.headers:
            headers[h] = request.headers[h]

    try:
        import requests
        if request.method == 'POST':
            req_data = request.get_data()
            g_resp = requests.post(target_url, params=params, data=req_data, headers=headers, timeout=(10, 25))
        else:
            g_resp = requests.get(target_url, params=params, headers=headers, timeout=(10, 25))

        res = Response(g_resp.content, status=g_resp.status_code)
        for h, v in g_resp.headers.items():
            if h.lower() in ['content-type']:
                res.headers[h] = v
        res.headers['Access-Control-Allow-Origin'] = '*'
        return res
    except Exception as ex:
        return jsonify({'error': {'message': f'Proxy forwarding error: {str(ex)}'}}), 502


@ai_bp.route('/api/ai/test_gemini', methods=['POST'])
def test_gemini_route():
    """تست صحت و اتصال کلید API گوگل جمینای از پنل تنظیمات"""
    if 'user_id' not in session or not (session.get('role') in ['admin', 'manager'] or is_admin()):
        return jsonify({'success': False, 'message': 'دسترسی غیرمجاز (فقط مدیریت)'}), 403
    st = Settings.query.first()
    api_key = request.form.get('gemini_api_key', '').strip()
    if not api_key and request.is_json:
        api_key = request.json.get('gemini_api_key', '').strip()
    if not api_key:
        api_key = st.gemini_api_key if st else None
    if not api_key:
        return jsonify({'success': False, 'message': 'کلید API وارد نشده است.'}), 400
    
    model = request.form.get('gemini_model', 'gemini-3.8-flash').strip() or 'gemini-3.8-flash'
    is_foreign = bool(os.environ.get('RENDER') or os.environ.get('RENDER_INSTANCE_ID'))
    
    base_url = (request.form.get('gemini_base_url') or (request.json.get('gemini_base_url') if request.is_json else None) or (st.gemini_base_url if st else None) or 'https://tahmasebi-app.onrender.com/api/ai/proxy').strip()
    if not is_foreign and (not base_url or 'googleapis.com' in base_url or 'workers.dev' in base_url):
        base_url = 'https://tahmasebi-app.onrender.com/api/ai/proxy'
    
    # نگاشت هوشمند مدل‌ها به مدل‌های رسمی، فعال و باثبات Google API
    MODEL_ALIAS_MAP = {
        'gemini-3.8-flash': ['gemini-3.1-flash-lite', 'gemini-3.5-flash-lite', 'gemini-3-flash-preview'],
        'gemini-3.1-flash-lite': ['gemini-3.1-flash-lite', 'gemini-3.5-flash-lite'],
        'gemini-3.5-flash-lite': ['gemini-3.5-flash-lite', 'gemini-3.1-flash-lite'],
        'gemini-3-flash': ['gemini-3.1-flash-lite', 'gemini-3-flash-preview'],
        'gemini-2.5-flash': ['gemini-3.1-flash-lite', 'gemini-3-flash-preview'],
        'gemini-1.5-pro': ['gemini-3.1-flash-lite', 'gemini-3-flash-preview'],
        'gemini-1.5-flash': ['gemini-3.1-flash-lite', 'gemini-3.5-flash-lite']
    }
    candidate_test_models = MODEL_ALIAS_MAP.get(model, [model, 'gemini-3.1-flash-lite', 'gemini-3.5-flash-lite'])

    # تست مستقیم و پرسرعت از طریق پروکسی تنظیم شده REST API (بدون فیلترینگ و بدون تایم‌اوت در ایران)
    payload = {
        "contents": [{"parts": [{"text": "وضعیت اتصال هوش مصنوعی را در یک کلمه بنویس: فعال"}]}]
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key
    }
    import requests
    import re
    last_err_msg = "پاسخی از سرور گوگل دریافت نشد."
    for cand in candidate_test_models:
        url = f"{base_url.rstrip('/')}/v1beta/models/{cand}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=(8, 15))
            if resp.status_code == 200:
                if st:
                    st.gemini_api_key = api_key
                    st.gemini_model = model
                    st.gemini_base_url = base_url
                    db.session.commit()
                return jsonify({'success': True, 'message': f'ارتباط با Google AI Pro (مدل {model} / {cand}) با موفقیت برقرار شد و تنظیمات ذخیره گردید! ✅'})
            else:
                raw_text = resp.text or ''
                clean_text = re.sub(r'<[^>]*>', '', raw_text).strip()
                if resp.status_code == 429:
                    last_err_msg = "خطای ۴۲۹ گوگل (محدودیت تعداد درخواست در دقیقه): سقف حساب رایگان پر شده است. لطفاً ۱ دقیقه صبر کرده و مجدداً دکمه تست را بزنید."
                    break
                elif resp.status_code == 403:
                    last_err_msg = (
                        f"خطای ۴۰۳ گوگل: دسترسی نامعتبر یا محدودیت جغرافیایی/تحریم آی‌پی.\n"
                        f"• در صورت استفاده در سرور ایران (لیارا)، سیستم به طور خودکار از پروکسی ضدتحریم رندر استفاده خواهد کرد.\n"
                        f"• همچنین در Google Cloud Console بررسی کنید سرویس Generative Language API فعال باشد."
                    )
                elif resp.status_code == 401 and "ACCESS_TOKEN_TYPE_UNSUPPORTED" in raw_text:
                    last_err_msg = (
                        f"خطای ۴۰۱ گوگل (ACCESS_TOKEN_TYPE_UNSUPPORTED):\n"
                        f"کلید وارد شده با پیشوند AQ به عنوان کلید پروژه محدود تعریف شده است.\n"
                        f"راهکار: در صفحه Google AI Studio روی Create API key کلیک کرده و Create in new project را انتخاب کنید."
                    )
                else:
                    last_err_msg = f"خطای سرویس گوگل ({resp.status_code}): {clean_text[:180]}"
        except Exception as ex:
            last_err_msg = f'خطای شبکه در ارتباط با گوگل: {str(ex)}'

    return jsonify({'success': False, 'message': last_err_msg}), 400


@ai_bp.route('/api/ai/copilot', methods=['POST'])
def api_ai_copilot():
    """ستون ۱: دستیار استراتژیک و هوشمند کسب‌وکار ویژه مدیریت فروشگاه"""
    if 'user_id' not in session or not (session.get('role') in ['admin', 'manager'] or is_admin()):
        return jsonify({'success': False, 'message': 'دسترسی فقط ویژه مدیریت فروشگاه است.'}), 200

    query = ''
    if request.is_json:
        query = request.json.get('query', '').strip()
    if not query:
        query = request.form.get('query', '').strip()

    if not query:
        return jsonify({'success': False, 'message': 'لطفاً پرسش یا درخواست خود را مطرح فرمایید.'}), 200

    user = db.session.get(User, session.get('user_id'))
    user_name = user.full_name if user else 'مدیر گرامی'

    try:
        res = ai_business_copilot(query, user_name=user_name)
    except Exception as e:
        res = {'success': False, 'message': f'خطا در پردازش دستیار هوشمند: {str(e)}'}
    return jsonify(res), 200


@ai_bp.route('/api/ai/suggest_cross_sell', methods=['POST'])
def api_ai_suggest_cross_sell():
    """ستون ۲: موتور هوشمند پیشنهاد اقلام مکمل سبد خرید (Cross-Selling & Upselling)"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً ابتدا وارد سیستم شوید.'}), 200

    items = []
    categories = []
    if request.is_json:
        items = request.json.get('items', [])
        categories = request.json.get('categories', [])
    else:
        raw_items = request.form.get('items', '')
        if raw_items:
            items = [x.strip() for x in raw_items.split(',') if x.strip()]
        raw_cats = request.form.get('categories', '')
        if raw_cats:
            categories = [x.strip() for x in raw_cats.split(',') if x.strip()]

    try:
        res = ai_suggest_cross_sell(items, categories)
    except Exception as e:
        res = {'success': False, 'message': f'خطا در پیشنهاد مکمل: {str(e)}', 'suggestions': []}
    return jsonify(res), 200


@ai_bp.route('/api/ai/extract_product_box', methods=['POST'])
def api_ai_extract_product_box():
    """ستون ۳: استخراج و ثبت آنی کالا در انبار و کاتالوگ از روی تصویر جعبه/کارتن/بارکد"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً وارد سیستم شوید.'}), 200

    image_bytes = None
    mime_type = 'image/jpeg'

    file = request.files.get('box_image') or request.files.get('file') or request.files.get('image')
    if file and file.filename:
        mime_type = file.content_type or 'image/jpeg'
        image_bytes = file.read()
    elif request.is_json or request.form.get('image_base64'):
        b64_data = request.json.get('image_base64', '') if request.is_json else request.form.get('image_base64', '')
        if b64_data:
            if ',' in b64_data:
                header, encoded = b64_data.split(',', 1)
                if 'png' in header:
                    mime_type = 'image/png'
                elif 'webp' in header:
                    mime_type = 'image/webp'
            else:
                encoded = b64_data
            try:
                image_bytes = base64.b64decode(encoded)
            except Exception:
                image_bytes = None

    if not image_bytes:
        return jsonify({'success': False, 'message': 'تصویر جعبه یا بارکد کالا دریافت نشد.'}), 200

    try:
        res = ai_extract_product_from_box(image_bytes, mime_type=mime_type)
    except Exception as e:
        res = {'success': False, 'message': f'خطا در پردازش تصویر جعبه: {str(e)}'}
    return jsonify(res), 200


@ai_bp.route('/api/ai/customer_risk/<int:customer_id>', methods=['GET'])
def api_ai_customer_risk(customer_id):
    """ستون ۴: رادار هوشمند ریسک اعتباری مشتری و پیش‌نویس پیامک هوشمند پیگیری/تشکر"""
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً وارد شوید.'}), 200

    try:
        res = ai_customer_credit_risk(customer_id)
    except Exception as e:
        res = {'success': False, 'message': f'خطا در ارزیابی ریسک مشتری: {str(e)}'}
    return jsonify(res), 200


@ai_bp.route('/api/ai/audit_anomalies', methods=['GET'])
def api_ai_audit_anomalies():
    """ستون ۵: دیده‌بان ممیزی و کشف خطاهای مالی، فروش با زیان و تخفیف‌های غیرمجاز - همگام با ماه جاری"""
    if 'user_id' not in session or not (session.get('role') in ['admin', 'manager'] or is_admin()):
        return jsonify({'success': False, 'message': 'دسترسی فقط ویژه مدیریت سیستم است.'}), 200

    now_j = jdatetime.datetime.now()
    limit = safe_int(request.args.get('limit', 50), 50)
    month_arg = request.args.get('month', default=None)
    year_arg = request.args.get('year', default=None)

    # اگر ماه مشخص نشده باشد، به صورت خودکار ماه جاری قرار می‌گیرد
    if month_arg is None or month_arg == '':
        selected_month = now_j.month
    elif str(month_arg).lower() in ['all', '0']:
        selected_month = None
    else:
        selected_month = safe_int(month_arg, now_j.month)

    if year_arg is None or year_arg == '':
        selected_year = now_j.year
    elif str(year_arg).lower() in ['all', '0']:
        selected_year = None
    else:
        selected_year = safe_int(year_arg, now_j.year)

    tenant_id = get_current_tenant_id()
    try:
        res = ai_audit_store_anomalies(limit=limit, year=selected_year, month=selected_month, tenant_id=tenant_id)
        if isinstance(res, dict):
            anomalies = res.get('anomalies', [])
            summary = res.get('summary', {})
        else:
            anomalies = res
            summary = {}
        return jsonify({
            'success': True,
            'anomalies': anomalies,
            'summary': summary,
            'count': len(anomalies)
        }), 200
    except Exception as e:
        app.logger.error(f"Audit watchdog crash: {e}")
        return jsonify({
            'success': False,
            'message': f'خطا در واکشی ممیزی: {str(e)}',
            'anomalies': [],
            'summary': {},
            'count': 0
        }), 200


@ai_bp.route('/api/ai/parse_invoice', methods=['POST'])
def api_parse_invoice():
    if 'user_id' not in session:
        return jsonify({'success': False, 'message': 'لطفاً وارد سیستم شوید'}), 200
    
    data = request.get_json() or {}
    raw_text = data.get('text', '')
    res = parse_smart_invoice_text(raw_text, session.get('shop_id', 1))
    return jsonify(res)


