# -*- coding: utf-8 -*-
{
    'name': 'Meeting Minutes: Project',
    'version': '18.0.1.3.0',
    'category': 'Productivity',
    'summary': 'Meeting minutes bring the customer project into their to-dos',
    'description': """
Meeting Minutes — Project
=========================
Installed automatically when Meeting Minutes and the activity Project bridge are
both installed.

* "Project" on meeting minutes: the project of the first customer company that has
  an open project (customer companies come from the calendar event attendees);
  can be changed on the meeting minutes
* To-dos created from meeting minutes get that project and its customer: no need
  to pick them in the Create To-do dialog ("/ create to-do" in the editor pre-fills
  the target document with the project)
* To-dos created by code from a note (e.g. AI suggestions) get the project as well
* "Reference Materials" on tasks: link meeting minutes and notes (same widget as reports);
  notes that to-dos on a task were created from are added automatically
* "Reference Materials" on projects: notes whose project is this project, plus notes linked by hand
    """,
    'author': 'Dobtor S.I.',
    'website': 'https://www.dobtor.com',
    'depends': [
        'dobtor_meeting_minutes',
        'dobtor_mail_activity_project',
    ],
    'data': [
        'views/note_views.xml',
        'views/project_task_views.xml',
    ],
    'post_init_hook': '_post_init_hook',
    'installable': True,
    'auto_install': True,
    'license': 'OPL-1',
}
