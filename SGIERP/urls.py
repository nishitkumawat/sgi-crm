"""SGIERP URL configuration — mounted at /sgi_erp/"""
from django.urls import path
from SGIERP.views import (
    login_view, logout_view, forgot_password_view, verify_otp_view, reset_password_view, signup_view,
    dashboard,
    table_pdf_export, item_catalog, item_catalog_pdf, inventory_list, inventory_pdf, item_create, item_edit, item_detail, item_delete, add_stock, inventory_entry_edit, inventory_entry_delete, stock_move_view, completed_stock, rejected_stock, stock_history, item_groups, process_wise_stock, assignee_wise_stock, process_history, assignee_history,
    machine_list, machine_create, machine_edit, machine_detail, machine_bom_export, machine_delete,
    planning_view, planning_list, planning_create, planning_detail, planning_item_detail, planning_edit, planning_delete, planning_reorder, planning_mark_done, planning_add_item, planning_delete_item, planning_update_qty, planning_update_tag, planning_sync_tags,
    dispatch_list, dispatch_create, dispatch_detail, dispatch_challan, dispatch_delete, dispatch_bom_preview, dispatch_complete_shortage,
    challan_list, challan_create, challan_detail, challan_print,
    settings_view, process_create_edit, process_delete, user_list, user_create_edit, assignee_create_edit, assignee_delete, save_erp_config, save_process_alert_interval, change_delete_passcode,
    error_view,
    process_age_alert_check, process_age_alerts, process_age_alert_delete, process_age_alert_delete_all,
)

app_name = 'sgierp'

urlpatterns = [
    path('alerts/', process_age_alerts, name='alerts'),
    path('alerts/check/', process_age_alert_check, name='alerts_check'),
    path('alerts/<int:alert_id>/delete/', process_age_alert_delete, name='alert_delete'),
    path('alerts/delete-all/', process_age_alert_delete_all, name='alerts_delete_all'),
    path('exports/table/pdf/', table_pdf_export, name='table_pdf_export'),
    # ---- Auth ----
    path('auth/login/', login_view, name='login'),
    path('auth/logout/', logout_view, name='logout'),
    path('auth/signup/', signup_view, name='signup'),
    path('auth/forgot-password/', forgot_password_view, name='forgot_password'),
    path('auth/verify-otp/', verify_otp_view, name='verify_otp'),
    path('auth/reset-password/', reset_password_view, name='reset_password'),

    # ---- Dashboard ----
    path('', dashboard, name='dashboard'),
    path('dashboard/', dashboard, name='dashboard_alt'),

    # ---- Inventory ----
    path('catalog/', item_catalog, name='item_catalog'),
    path('catalog/export/pdf/', item_catalog_pdf, name='item_catalog_pdf'),
    path('inventory/', inventory_list, name='inventory'),
    path('inventory/export/pdf/', inventory_pdf, name='inventory_pdf'),
    path('inventory/add/', add_stock, name='add_stock'),
    path('inventory/entry/<int:entry_id>/edit/', inventory_entry_edit, name='inventory_entry_edit'),
    path('inventory/entry/<int:entry_id>/delete/', inventory_entry_delete, name='inventory_entry_delete'),
    path('catalog/add/', item_create, name='item_create'),
    path('catalog/item/<int:item_id>/', item_detail, name='item_detail'),
    path('catalog/item/<int:item_id>/edit/', item_edit, name='item_edit'),
    path('catalog/item/<int:item_id>/delete/', item_delete, name='item_delete'),
    path('inventory/move/', stock_move_view, name='stock_move'),
    path('inventory/completed/', completed_stock, name='completed_stock'),
    path('inventory/rejected/', rejected_stock, name='rejected_stock'),
    path('inventory/history/', stock_history, name='stock_history'),
    path('inventory/groups/', item_groups, name='item_groups'),
    path('inventory/by-process/', process_wise_stock, name='process_wise_stock'),
    path('inventory/by-assignee/', assignee_wise_stock, name='assignee_wise_stock'),
    path('inventory/by-process/<int:process_id>/history/', process_history, name='process_history'),
    path('inventory/by-assignee/<int:assignee_id>/history/', assignee_history, name='assignee_history'),
    path('inventory/setup/', settings_view, name='inventory_setup'),

    # ---- Machines ----
    path('machines/', machine_list, name='machine_list'),
    path('machines/add/', machine_create, name='machine_create'),
    path('machines/<int:machine_id>/bom/export/', machine_bom_export, name='machine_bom_export'),
    path('machines/<int:machine_id>/', machine_detail, name='machine_detail'),
    path('machines/<int:machine_id>/edit/', machine_edit, name='machine_edit'),
    path('machines/<int:machine_id>/delete/', machine_delete, name='machine_delete'),

    # ---- Planning (Single Global Plan) ----
    path('planning/', planning_view, name='planning_list'),
    path('planning/item/<int:item_id>/', planning_item_detail, name='planning_item_detail'),
    path('planning/add/', planning_add_item, name='planning_add_item'),
    path('planning/item/<int:item_id>/delete/', planning_delete_item, name='planning_delete_item'),
    path('planning/item/<int:item_id>/done/', planning_mark_done, name='planning_mark_done'),
    path('planning/item/<int:item_id>/update-qty/', planning_update_qty, name='planning_update_qty'),
    path('planning/item/<int:item_id>/update-tag/', planning_update_tag, name='planning_update_tag'),
    path('planning/sync-tags/', planning_sync_tags, name='planning_sync_tags'),
    path('planning/reorder/', planning_reorder, name='planning_reorder'),
    path('planning/new/', planning_create, name='planning_create'),
    path('planning/<int:plan_id>/', planning_detail, name='planning_detail'),
    path('planning/<int:plan_id>/edit/', planning_edit, name='planning_edit'),
    path('planning/<int:plan_id>/delete/', planning_delete, name='planning_delete'),

    # ---- Dispatch ----
    path('dispatch/', dispatch_list, name='dispatch_list'),
    path('dispatch/new/', dispatch_create, name='dispatch_create'),
    path('dispatch/bom-preview/', dispatch_bom_preview, name='dispatch_bom_preview'),
    path('dispatch/complete-shortage/', dispatch_complete_shortage, name='dispatch_complete_shortage'),
    path('dispatch/<int:dispatch_id>/', dispatch_detail, name='dispatch_detail'),
    path('dispatch/<int:dispatch_id>/delete/', dispatch_delete, name='dispatch_delete'),
    path('dispatch/<int:dispatch_id>/challan/', dispatch_challan, name='dispatch_challan'),

    # ---- Challans ----
    path('challans/', challan_list, name='challan_list'),
    path('challans/new/', challan_create, name='challan_create'),
    path('challans/<int:challan_id>/', challan_detail, name='challan_detail'),
    path('challans/<int:challan_id>/print/', challan_print, name='challan_print'),

    # ---- Admin / Settings ----
    path('settings/', settings_view, name='settings'),
    path('settings/processes/', settings_view, name='settings_processes'),
    path('settings/assignees/', settings_view, name='settings_assignees'),
    path('settings/users/', user_list, name='settings_users'),
    path('settings/process/add/', process_create_edit, name='process_create'),
    path('settings/process/<int:process_id>/edit/', process_create_edit, name='process_edit'),
    path('settings/process/<int:process_id>/delete/', process_delete, name='process_delete'),
    path('settings/users/add/', user_create_edit, name='user_create'),
    path('settings/users/<int:user_id>/edit/', user_create_edit, name='user_edit'),
    path('settings/assignee/add/', assignee_create_edit, name='assignee_create'),
    path('settings/assignee/<int:assignee_id>/edit/', assignee_create_edit, name='assignee_edit'),
    path('settings/assignee/<int:assignee_id>/delete/', assignee_delete, name='assignee_delete'),
    path('settings/config/save/', save_erp_config, name='save_erp_config'),
    path('settings/alerts/save/', save_process_alert_interval, name='save_process_alert_interval'),
    path('settings/delete-passcode/', change_delete_passcode, name='change_delete_passcode'),

    # ---- Error Handling ----
    path('error/<int:error_code>/', error_view, name='error'),
    path('error/', error_view, name='error_default'),
]
