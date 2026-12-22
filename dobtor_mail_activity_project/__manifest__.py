# -*- coding: utf-8 -*-
{
    'name': 'Advanced Activity Management - Project & Timesheet',
    'version': '18.0.1.6.0',
    'category': 'Productivity',
    'summary': 'Project link and timesheet logging for Advanced Activity Management',
    'description': """
Bridge between dobtor_mail_activity and Project / Timesheets
============================================================
Installed automatically when Project and Timesheets are installed.

* Project field on activities (relation diagram, customer fallback)
* Log time into timesheets when completing an activity
* "Log Time" afterwards (also for completed activities) once a project is linked
* Default timesheet project per company
* Cost centers: timesheets never carry the cost center plan (payroll does),
  timesheet coverage report, cost setup check
* Hides project_todo's own To-do app (dobtor_mail_activity provides one)
* "Related To-dos" on tasks (incl. sub-tasks and completed ones) and "Create Related To-do"
    """,
    'author': 'Dobtor S.I.',
    'website': 'https://www.dobtor.com',
    'depends': [
        'dobtor_mail_activity',
        'project',
        'project_todo',
        'hr_timesheet',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'security/party_security.xml',
        'security/template_security.xml',
        'data/project_progress_cron.xml',
        'data/transfer_config_data.xml',
        'views/mail_activity_views.xml',
        'views/mail_activity_timesheet_views.xml',
        'views/res_company_views.xml',
        'views/res_config_settings_views.xml',
        'views/project_todo_override.xml',
        'views/activity_cost_coverage_views.xml',
        'views/activity_plan_views.xml',
        'views/project_task_views.xml',
        'views/project_party_views.xml',
        'views/res_partner_views.xml',
        'views/project_progress_views.xml',
        'views/project_task_todo_views.xml',
        'views/project_template_views.xml',
        'views/project_template_apply_views.xml',
        'views/activity_plan_apply_views.xml',
        'views/project_step_views.xml',
        'views/discuss_channel_views.xml',
        'views/mail_activity_create_task_views.xml',
    ],
    'installable': True,
    'auto_install': True,
    'license': 'OPL-1',
}
