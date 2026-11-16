# -*- coding: utf-8 -*-
from werkzeug.routing import Rule

from blueprints.core import core_bp
from blueprints.pos import pos_bp
from blueprints.inventory import inventory_bp
from blueprints.workshop import workshop_bp
from blueprints.finance import finance_bp
from blueprints.ai import ai_bp
from blueprints.analytics import analytics_bp


def register_blueprints(app):
    """
    ثبت کلیه بلوپرینت‌های استاندارد فلاسک در اپلیکیشن
    با ایجاد خودکار Endpoint Alias جهت حفظ ۱۰۰٪ سازگاری با تمامی فراخوانی‌های url_for قبلی
    """
    blueprints = [
        core_bp,
        pos_bp,
        inventory_bp,
        workshop_bp,
        finance_bp,
        ai_bp,
        analytics_bp
    ]

    for bp in blueprints:
        app.register_blueprint(bp)

    # ایجاد خودکار Endpoint Alias برای حفظ سازگاری کامل url_for('name') و url_for('blueprint.name')
    for rule in list(app.url_map.iter_rules()):
        if '.' in rule.endpoint:
            base_endpoint = rule.endpoint.split('.', 1)[1]
            if base_endpoint not in app.view_functions and rule.endpoint in app.view_functions:
                app.view_functions[base_endpoint] = app.view_functions[rule.endpoint]
                alias_rule = Rule(rule.rule, endpoint=base_endpoint, methods=rule.methods)
                app.url_map.add(alias_rule)
