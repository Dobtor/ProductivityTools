# -*- coding: utf-8 -*-
{
    'name': 'Meeting Minutes',
    'version': '18.0.4.12.1',
    'category': 'Productivity',
    'summary': 'Notes and meeting minutes: personal notes, recording, transcription, AI summary and signatures',
    'description': """
Notes & Meeting Minutes
=======================
Personal notes (note.note: stages, tags, archive, "Personal Notes" app) and
complete meeting minutes management. Integrates with dobtor_mail_activity:
source note / referenced notes on activities, related notes in chatter,
to-do lists inside notes, weekly schedule notes.

* Recording & Transcription (switchable provider)
  - Browser-based audio recording
  - Speech-to-text with speaker diarization: AssemblyAI / OpenAI Whisper /
    whisperX built in; more providers via add-on modules
    (e.g. *dobtor_meeting_minutes_twm* for Taiwan Mobile ASR)
  - The provider is recorded on each recording when submitted, so switching
    providers never breaks work in progress; each provider keeps its own key
  - Multi-segment recording with automatic time offset merging
  - Inline audio player and transcript editing

* AI Meeting Summary (switchable provider)
  - Prompt templates (formal / brainstorm / standup / project presets)
  - Per-attempt summary log; synchronous and asynchronous providers
  - No provider built in: install *dobtor_meeting_minutes_twm* (Taiwan Mobile)
    or *dobtor_ai_bridge_meeting_minutes* (AI Hub)

* Transcript Export
  - Export transcript as TXT or SRT

* Signature Workflow
  - Portal-based multi-party signature
  - Email notifications for signing requests
  - PDF report generation

* Portal Access
  - Token-based access for signers
  - Meeting detail view with signature modal

* Tracking Items & Meeting Items (docs/MEETING_ITEMS.md)
  - Tracking Items: open reports / to-dos of the customer or project, read live;
    close, postpone or reassign them during the meeting (written back with a
    "confirmed at the meeting" note, the minutes added as reference material)
  - Meeting Items: decisions and to-dos kept apart from the content; customer
    and internal versions; the customer version goes with the signature e-mail
    and PDF and is frozen when sent for signature

* Interactive Pages in Notes
  - "/" > Interactive Page inserts an HTML file (with JavaScript) that runs
    inside the note, in a sandboxed frame without access to Odoo or the network
    """,
    'author': 'Dobtor S.I.',
    'website': 'https://www.dobtor.com',
    'depends': [
        'dobtor_mail_activity',
        'calendar',
        'portal',
    ],
    'data': [
        # Security
        'security/security.xml',
        'security/interactive_page_security.xml',
        'security/ir.model.access.csv',
        'security/note_summary_security.xml',
        # Reports
        'report/ir_actions_report.xml',
        'report/report_meeting_minutes_templates.xml',
        'report/report_meeting_minutes_summary.xml',
        # Data
        'data/note_stage_data.xml',
        'data/transfer_config_data.xml',
        'data/mail_template_data.xml',
        'data/cron_data.xml',
        'data/summary_template_data.xml',
        'data/note_template_data.xml',
        # Views — 筆記本體（自 dobtor_mail_activity 搬入）先於會議記錄擴充
        'views/note_base_views.xml',
        'views/note_stage_views.xml',
        'views/note_tag_views.xml',
        'views/mail_activity_note_views.xml',
        'views/calendar_event_views.xml',
        'views/note_views.xml',
        'views/note_template_views.xml',
        'views/note_glossary_views.xml',
        'views/note_recording_views.xml',
        'views/note_transcribe_log_views.xml',
        'views/note_transcribe_job_views.xml',
        'views/note_transcribe_usage_views.xml',
        'views/note_summary_template_views.xml',
        'views/note_summary_log_views.xml',
        'views/note_summary_form_views.xml',
        'views/note_meeting_item_views.xml',
        'views/note_signature_views.xml',
        'views/res_company_views.xml',
        'views/res_config_settings_views.xml',
        'views/menu_views.xml',
        'views/note_summary_menu_views.xml',
        # Portal
        'views/meeting_portal_templates.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'dobtor_meeting_minutes/static/src/components/**/*',
            'dobtor_meeting_minutes/static/src/views/**/*',
            'dobtor_meeting_minutes/static/src/web/**/*',
            'dobtor_meeting_minutes/static/src/scss/**/*',
            'dobtor_meeting_minutes/static/src/editor/**/*',
        ],
        'web.assets_tests': [
            'dobtor_meeting_minutes/static/tests/tours/**/*',
        ],
    },
    'installable': True,
    'auto_install': False,
    'application': True,
    'license': 'OPL-1',
    'pre_init_hook': '_pre_init_hook',
    'post_init_hook': '_post_init_hook',
}
