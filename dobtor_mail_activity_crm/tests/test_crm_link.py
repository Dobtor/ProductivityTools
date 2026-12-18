# -*- coding: utf-8 -*-

from datetime import date, timedelta

from odoo import fields
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools.translate import code_translations


@tagged('post_install', '-at_install')
class TestActivityCrmLink(TransactionCase):

    def test_timesheet_project_from_lead(self):
        project = self.env['project.project'].create({'name': 'Lead Project'})
        lead = self.env['crm.lead'].create({'name': 'Lead', 'project_id': project.id})
        act = self.env['mail.activity'].create({
            'summary': 'l', 'date_deadline': date.today(),
            'res_model_id': self.env['ir.model']._get_id('crm.lead'),
            'res_id': lead.id,
        })
        self.assertEqual(act._get_timesheet_project(), project)
        self.assertEqual(act._project_from_res('crm.lead', lead.id), project)


@tagged('post_install', '-at_install')
class TestNextMeetingLabel(TransactionCase):
    """會議按鈕的「Next Meeting」用本模組的譯文，不用原生 CRM 的「下次面試」。"""

    def test_label_uses_this_module_translation(self):
        self.env['res.lang']._activate_lang('zh_TW')
        user = new_test_user(
            self.env, login='meeting_label', email='meeting_label@example.com',
            groups='sales_team.group_sale_salesman', lang='zh_TW')
        lead = self.env['crm.lead'].create({'name': 'Label', 'type': 'opportunity', 'user_id': user.id})
        self.env['calendar.event'].create({
            'name': 'Visit', 'opportunity_id': lead.id,
            'start': fields.Datetime.now() + timedelta(days=2),
            'stop': fields.Datetime.now() + timedelta(days=2, hours=1),
        })

        def translated(module):
            return code_translations.get_python_translations(module, 'zh_TW').get('Next Meeting')

        self.assertEqual(translated('crm'), '下次面試', "native wording changed: the override may go")
        label = lead.with_user(user).with_context(lang='zh_TW').meeting_display_label
        self.assertNotEqual(label, translated('crm'))
        self.assertEqual(label, translated('dobtor_mail_activity_crm') or 'Next Meeting')
        lead.invalidate_recordset()  # 同一交易換語言，計算值仍在快取
        self.assertEqual(lead.with_context(lang='en_US').meeting_display_label, 'Next Meeting')
