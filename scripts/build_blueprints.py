# -*- coding: utf-8 -*-
import ast
import os

with open('app.py', encoding='utf-8') as f:
    source = f.read()
    raw_lines = source.splitlines(keepends=True)

tree = ast.parse(source)

func_map = {}
for node in tree.body:
    if isinstance(node, ast.FunctionDef):
        routes = []
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call) and getattr(dec.func, 'attr', '') == 'route':
                rule = dec.args[0].value if dec.args and isinstance(dec.args[0], ast.Constant) else ''
                routes.append(rule)
        if routes:
            start_line = min(dec.lineno for dec in node.decorator_list)
            end_line = getattr(node, 'end_lineno', node.lineno)
            func_map[node.name] = (start_line, end_line)

print(f'Total route functions found: {len(func_map)}')

groups = {
    'pos': [
        'pos_v2_view', 'add_invoice', 'convert_proforma', 'settle_deposit',
        'api_check_invoice_number', 'edit_invoice', 'print_invoice_a4',
        'print_invoice_thermal', 'public_view_invoice', 'send_invoice_sms_action',
        'api_invoice_details'
    ],
    'inventory': [
        'inventory_view', 'add_inventory_item', 'edit_inventory_item', 'delete_inventory_item',
        'stocktaking_adjust', 'api_quick_stock', 'api_batch_quick_stock',
        'api_inventory_catalog_stock', 'api_catalog_quick_price', 'catalog_view',
        'add_catalog_item', 'edit_catalog_item', 'delete_catalog_item', 'delete_all_catalog',
        'import_catalog_excel', 'download_sample_excel', 'batch_price_update',
        'api_catalog_search', 'api_barcode_lookup', 'faucet_wizard', 'seed_abs_faucets',
        'request_transfer', 'approve_transfer', 'reject_transfer',
        'warehouse_purchases_view', 'add_warehouse_purchase', 'delete_warehouse_purchase'
    ],
    'workshop': [
        'admin_vanity_production', 'api_workshop_data', 'api_workshop_save_model',
        'api_workshop_delete_model', 'api_workshop_save_stage', 'api_workshop_delete_stage',
        'api_workshop_save_logs', 'api_workshop_delete_log', 'api_workshop_reset',
        'workshop_orders_hub', 'api_create_workshop_order', 'api_update_workshop_order_status',
        'api_get_workshop_order', 'api_update_workshop_order', 'api_delete_workshop_order',
        'print_workshop_order', 'api_share_workshop_order_text'
    ],
    'finance': [
        'add_bank_account', 'delete_bank_account', 'update_shops_rent', 'api_customer_lookup',
        'api_customer_search', 'payroll_view', 'update_user_base_salary', 'add_user_advance',
        'customers_view', 'add_customer', 'edit_customer', 'api_customer_invoices',
        'cheques_view', 'add_manual_cheque', 'delete_cheque', 'customer_statement',
        'update_cheque_status', 'api_customer_ledger', 'add_petty_deposit', 'add_expense',
        'export_excel', 'export_invoices_excel', 'export_inventory_excel',
        'export_debtors_excel', 'export_payroll_excel', 'export_monthly_summary_excel',
        'collective_commissions_view', 'export_collective_commissions_excel',
        'update_commission'
    ],
    'ai': [
        'api_scan_invoice', 'ai_external_proxy', 'test_gemini_route', 'api_ai_copilot',
        'api_ai_suggest_cross_sell', 'api_ai_extract_product_box', 'api_ai_customer_risk',
        'api_ai_audit_anomalies', 'api_parse_invoice'
    ],
    'core': [
        'favicon', 'serve_avatar', 'serve_invoice_image', 'health_ping', 'serve_sw',
        'serve_manifest', 'index', 'login', 'logout', 'register_store',
        'super_admin_dashboard', 'super_admin_toggle_tenant', 'super_admin_extend_plan',
        'seller_dashboard', 'admin_dashboard', 'user_profile', 'api_upload_avatar',
        'set_custom_password', 'admin_change_own_password', 'edit_user', 'delete_user',
        'delete_invoice', 'store_settings_view', 'test_sms_route', 'add_shop', 'edit_shop',
        'delete_shop', 'update_settings', 'add_user', 'api_shift_summary_today',
        'submit_shift_report', 'admin_shift_reports_view', 'verify_shift_report',
        'download_backup', 'api_backups_list', 'api_backups_create',
        'download_specific_backup', 'api_test_backup_email', 'api_admin_financial_summary'
    ]
}

os.makedirs('blueprints', exist_ok=True)

for group_name, funcs in groups.items():
    bp_var = f"{group_name}_bp"
    out_lines = [
        "# -*- coding: utf-8 -*-\n",
        "from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, send_from_directory, jsonify, Response, make_response\n",
        "from blueprints.common import *\n\n",
        f"{bp_var} = Blueprint('{group_name}', __name__)\n\n"
    ]
    for fn in funcs:
        start_line, end_line = func_map[fn]
        fn_lines = raw_lines[start_line - 1 : end_line]
        fn_text = ''.join(fn_lines)
        
        # Replace @app.route with @<bp>_bp.route
        fn_text = fn_text.replace('@app.route', f'@{bp_var}.route')
        
        if fn == 'admin_dashboard':
            # Fix permission check
            fn_text = fn_text.replace('if not has_vanity_production_access():', 'if not is_admin():')
            
        out_lines.append(fn_text)
        out_lines.append('\n\n')
        
    out_path = f'blueprints/{group_name}.py'
    with open(out_path, 'w', encoding='utf-8') as f_out:
        f_out.writelines(out_lines)
    print(f'Wrote {out_path} with {len(funcs)} functions')

print("All blueprint files generated successfully.")
