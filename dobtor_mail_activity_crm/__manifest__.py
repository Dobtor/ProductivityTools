# -*- coding: utf-8 -*-
{
    'name': 'Advanced Activity Management - CRM',
    'version': '18.0.1.3.0',
    'category': 'Productivity',
    'summary': 'CRM lead ↔ project link for Advanced Activity Management',
    'description': """
Bridge between dobtor_mail_activity_project and CRM / Sales
===========================================================
Installed automatically when CRM and Sales (sale_crm) are installed together
with the Project bridge.

* Project on CRM leads (create a project from a lead, tasks / timesheets smart buttons)
* Confirming a sales order writes the project back to its opportunity
* Activities on a lead log time into the lead's project
* Presales cost: opportunities default to their sales team's shared presales
  project; timesheets keep the opportunity (cost per opportunity, won / lost,
  lost reason) and move to the opportunity's own project when it gets one
* Sales team cost center: sales order lines are recorded on it
    """,
    'author': 'Dobtor S.I.',
    'website': 'https://www.dobtor.com',
    'depends': [
        'dobtor_mail_activity_project',
        'crm',
        'sale_crm',
    ],
    'data': [
        'security/party_security.xml',
        'views/crm_lead_views.xml',
        'views/crm_lead_party_views.xml',
        'views/crm_meeting_views.xml',
        'views/project_project_views.xml',
        'views/presales_report_views.xml',
    ],
    'installable': True,
    'auto_install': True,
    'license': 'OPL-1',
}
