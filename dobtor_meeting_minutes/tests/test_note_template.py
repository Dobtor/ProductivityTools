# -*- coding: utf-8 -*-
from datetime import datetime, timedelta

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestNoteTemplate(TransactionCase):
    """筆記／會議記錄範本：預設帶入、選範本載入（空白取代／有內容接後面）、佔位符、權限。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Template = cls.env['note.template']
        cls.standard = cls.env.ref('dobtor_meeting_minutes.note_template_meeting_standard')
        cls.user = new_test_user(cls.env, login='tmpl_user', groups='base.group_user')
        cls.other = new_test_user(cls.env, login='tmpl_other', groups='base.group_user')
        cls.acme = cls.env['res.partner'].create({'name': 'ACME', 'is_company': True})
        contact = cls.env['res.partner'].create({'name': '王小明', 'parent_id': cls.acme.id})
        start = datetime(2026, 12, 10, 2, 0)
        cls.event = cls.env['calendar.event'].create({
            'name': '導入週會', 'start': start, 'stop': start + timedelta(hours=1),
            'partner_ids': [Command.set(contact.ids)],
        })
        cls.weekly = cls.Template.create({
            'name': '週會', 'note_type': 'meeting', 'user_id': False,
            'body': '<p>{會議名稱}／{日期}</p><p>與會：{與會者}；客戶：{客戶}</p><h3>本週進度</h3>',
        })

    def test_standard_template_is_meeting_default(self):
        self.assertEqual(self.Template._get_default('meeting'), self.standard)
        self.assertFalse(self.Template._get_default('note'), '一般筆記預設沒有範本')

    def test_new_meeting_gets_default_template(self):
        note = self.env['note.note'].with_context(default_note_type='meeting').create({
            'note_type': 'meeting', 'calendar_event_ids': [Command.link(self.event.id)]})
        self.assertEqual(note.template_id, self.standard)
        self.assertIn('議程', note.memo)
        self.assertEqual(note.name, '導入週會', '第一行是會議名稱 → 成為標題')

    def test_calendar_button_uses_default_template(self):
        ctx = self.event.action_create_note()['context']
        self.assertEqual(ctx['default_template_id'], self.standard.id)
        with Form(self.env['note.note'].with_context(**ctx)) as form:
            self.assertEqual(form.template_id, self.standard)
            self.assertEqual(form.memo.count('議程'), 1, '預設內容不可重複帶入')
        note = form.record
        self.assertIn('導入週會', note.name)

    def test_switch_template_on_untouched_content_replaces(self):
        ctx = self.event.action_create_note()['context']
        with Form(self.env['note.note'].with_context(**ctx)) as form:
            form.template_id = self.weekly
            self.assertNotIn('議程', form.memo, '還沒寫東西就換範本 → 取代')
            self.assertIn('本週進度', form.memo)

    def test_placeholders(self):
        note = self.env['note.note'].create({
            'note_type': 'meeting', 'calendar_event_ids': [Command.link(self.event.id)],
            'template_id': self.weekly.id})
        self.assertIn('導入週會', note.memo)
        self.assertIn('王小明', note.memo)
        self.assertIn('ACME', note.memo)
        self.assertNotIn('{', note.memo)

    def test_placeholder_values_are_escaped(self):
        self.event.name = '<b>x</b>'
        note = self.env['note.note'].create({
            'note_type': 'meeting', 'calendar_event_ids': [Command.link(self.event.id)],
            'template_id': self.weekly.id})
        self.assertNotIn('<b>x</b>', note.memo)

    def test_existing_content_is_kept_and_template_appended(self):
        note = self.env['note.note'].create({'memo': '<p>我已經寫的內容</p>'})
        with Form(note) as form:
            form.template_id = self.weekly
            self.assertIn('我已經寫的內容', form.memo)
            self.assertIn('本週進度', form.memo)
            self.assertIn('<hr', form.memo)

    def test_api_create_with_memo_does_not_apply_template(self):
        note = self.env['note.note'].create({'note_type': 'meeting', 'memo': '<p>API 內容</p>'})
        self.assertNotIn('議程', note.memo)

    def test_personal_templates_are_private(self):
        mine = self.Template.with_user(self.user).create({
            'name': '我的格式', 'body': '<p>x</p>'})
        self.assertEqual(mine.user_id, self.user, '一般使用者建的是個人範本')
        visible = self.Template.with_user(self.other).search([])
        self.assertNotIn(mine, visible)
        self.assertIn(self.standard, visible, '共用範本大家都看得到')
        with self.assertRaises(AccessError):
            self.standard.with_user(self.user).write({'name': 'hack'})
        with self.assertRaises(AccessError):
            self.Template.with_user(self.user).create({'name': '冒充共用', 'user_id': False})

    def test_only_one_shared_default_per_type(self):
        with self.assertRaises(ValidationError):
            self.weekly.is_default = True
        with self.assertRaises(ValidationError):
            self.Template.create({'name': 'p', 'user_id': self.user.id, 'is_default': True})
