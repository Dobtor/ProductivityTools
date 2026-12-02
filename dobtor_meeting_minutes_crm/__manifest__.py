# -*- coding: utf-8 -*-
{
    'name': 'Meeting Minutes: CRM',
    'version': '18.0.1.0.1',
    'category': 'Productivity',
    'summary': 'Meeting minutes link to the customer opportunity: presales time is counted on it',
    'description': """
Meeting Minutes — CRM
=====================
Installed automatically when Meeting Minutes (with its Project bridge) and the
activity CRM bridge are installed.

* "Opportunity" on meeting minutes: the most recently updated open opportunity of
  the first customer company that has one; can be changed on the meeting minutes
* The meeting project follows the opportunity's project (while negotiating: the
  sales team's shared presales project)
* To-dos created from the meeting minutes belong to the opportunity: time logged on
  them counts as presales cost of the opportunity and moves to the delivery project
  when the opportunity gets its own project ("/ create to-do" in the editor
  pre-fills the target document with the opportunity)
    """,
    'author': 'Dobtor S.I.',
    'website': 'https://www.dobtor.com',
    'depends': [
        'dobtor_meeting_minutes_project',
        'dobtor_mail_activity_crm',
    ],
    'data': [
        'views/note_views.xml',
    ],
    'post_init_hook': '_post_init_hook',
    'installable': True,
    'auto_install': True,
    'license': 'OPL-1',
}
