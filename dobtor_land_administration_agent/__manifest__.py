# -*- coding: utf-8 -*-
{
    'name': 'Land Administration Agent Office Management',
    'version': '18.0.3.0.0',
    'category': 'Services/Project',
    'summary': 'Consultations, cases, parties, steps and weekly to-dos for land administration agents',
    'description': """
Land Administration Agent Office Management
===========================================
Screens, wording, access groups and master data for land administration agent offices.
All generic features (parties, templates, next step, channel link) live in the
Advanced Activity Management modules; this module only adds the land office layer.
    """,
    'author': 'Dobtor S.I.',
    'website': 'https://www.dobtor.com',
    'depends': [
        'dobtor_mail_activity_project',
        'dobtor_mail_activity_crm',
        'sale_crm',
        'contacts',
        # 甘特圖（dobtor_project）與 LINE（dobtor_line_message）不強制依賴：
        # 沒安裝時隱藏「看時程」與「LINE 對話」
    ],
    'data': [
        'security/groups.xml',
        'security/ir.model.access.csv',
        'security/land_case_security.xml',
        'data/stages.xml',
        'data/roles.xml',
        'data/case_types.xml',
        'data/activity_plans.xml',
        'data/project_templates.xml',
        'data/crm_stages.xml',
        'data/sources.xml',
        'data/lost_reasons.xml',
        'data/services.xml',
        'data/land_records.xml',
        'views/menus.xml',
        'views/consult_views.xml',
        'views/case_views.xml',
        'views/step_views.xml',
        'views/todo_views.xml',
        'views/party_views.xml',
        'views/template_views.xml',
        'views/land_case_record_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'dobtor_land_administration_agent/static/src/**/*',
        ],
    },
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'auto_install': False,
    'application': True,
    'license': 'OPL-1',
}
