# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMeetingProject(TransactionCase):
    """會議記錄帶客戶的專案；從會議記錄建立的待辦不用再選專案、客戶。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        P = cls.env['res.partner']
        cls.no_project = P.create({'name': 'A 沒專案', 'is_company': True})
        cls.acme = P.create({'name': 'B ACME', 'is_company': True})
        cls.acme_contact = P.create({'name': 'ACME 窗口', 'parent_id': cls.acme.id})
        cls.project = cls.env['project.project'].create({
            'name': 'ACME 導入', 'partner_id': cls.acme.id, 'allow_timesheets': True})

    def _meeting(self, partners):
        event = self.env['calendar.event'].create({
            'name': '會議', 'start': '2026-12-01 02:00:00', 'stop': '2026-12-01 03:00:00',
            'partner_ids': [(6, 0, partners.ids)],
        })
        return self.env['note.note'].create({
            'memo': '<p>m</p>', 'note_type': 'meeting',
            'calendar_event_ids': [(6, 0, event.ids)],
        })

    def test_first_customer_with_project(self):
        note = self._meeting(self.no_project | self.acme_contact)
        self.assertEqual(note.customer_partner_ids[0], self.no_project)
        self.assertEqual(note.project_id, self.project, '跳過沒有專案的客戶')

    def test_folded_stage_project_skipped(self):
        if 'stage_id' not in self.project._fields:
            self.skipTest('no project stages')
        done = self.env['project.project.stage'].create({'name': '完成', 'fold': True})
        self.project.stage_id = done
        self.assertFalse(self._meeting(self.acme_contact).project_id)

    def test_project_editable(self):
        note = self._meeting(self.acme_contact)
        other = self.env['project.project'].create({'name': '另一案'})
        note.project_id = other
        self.assertEqual(note.project_id, other)

    def test_activity_from_meeting_gets_project_and_customer(self):
        note = self._meeting(self.acme_contact)
        activity = self.env['mail.activity'].create({
            'summary': 'follow up', 'date_deadline': date.today(), 'note_id': note.id,
            'res_model_id': self.env['ir.model']._get_id('note.note'), 'res_id': note.id,
        })
        self.assertEqual(activity.project_id, self.project)
        self.assertEqual(activity.partner_id, self.acme)

    def test_customer_without_project(self):
        note = self._meeting(self.no_project)
        activity = self.env['mail.activity'].create({
            'summary': 'x', 'date_deadline': date.today(), 'note_id': note.id,
        })
        self.assertFalse(activity.project_id)
        self.assertEqual(activity.partner_id, self.no_project)

    def test_wizard_prefill_from_editor(self):
        """編輯器「/建立待辦」：必選目標文件 → 預填專案，按建立即可。"""
        note = self._meeting(self.acme_contact)
        Wizard = self.env['mail.activity.create.wizard'].with_context(
            default_note_id=note.id, default_target_required=True, default_summary='寄報價')
        wizard = Wizard.create({})
        self.assertEqual(wizard.project_id, self.project)
        self.assertEqual(wizard.partner_id, self.acme)
        self.assertEqual(wizard.target_ref, self.project)
        act_id = wizard.action_create_todo()['infos']['activity_id']
        activity = self.env['mail.activity'].browse(act_id)
        self.assertEqual(activity.project_id, self.project)
        self.assertEqual(activity.note_id, note)

    def test_wizard_prefill_inline_list(self):
        """內嵌清單：目標是會議記錄本身，專案與客戶預填。"""
        note = self._meeting(self.acme_contact)
        wizard = self.env['mail.activity.create.wizard'].with_context(
            active_model='note.note', active_id=note.id, default_note_id=note.id,
        ).create({'summary': 's'})
        self.assertEqual(wizard.project_id, self.project)
        self.assertEqual(wizard.partner_id, self.acme)

    def test_manual_choice_wins(self):
        note = self._meeting(self.acme_contact)
        other = self.env['project.project'].create({'name': '手選'})
        wizard = self.env['mail.activity.create.wizard'].with_context(
            default_note_id=note.id, default_project_id=other.id).create({'summary': 's'})
        self.assertEqual(wizard.project_id, other)

    def test_tracking_items_include_project(self):
        """追蹤事項：這個客戶的，加上這個專案的（客戶欄位沒填的專案待辦也列入）。"""
        other = self.env['res.partner'].create({'name': 'C 其他客戶', 'is_company': True})
        todo = self.env.ref('mail.mail_activity_data_todo')
        model_id = self.env['ir.model']._get('res.partner').id

        def act(summary, partner, **kw):
            return self.env['mail.activity'].create(dict({
                'summary': summary, 'activity_type_id': todo.id, 'res_model_id': model_id,
                'res_id': partner.id, 'date_deadline': date.today(), 'user_id': self.env.uid}, **kw))

        by_project = act('專案待辦', other, project_id=self.project.id)
        by_project.partner_id = False
        by_customer = act('客戶待辦', self.acme, partner_id=self.acme.id)
        unrelated = act('無關', other, partner_id=other.id)
        note = self._meeting(self.acme_contact)
        self.assertEqual(note.project_id, self.project)
        tracked = note.meeting_tracking_activity_ids
        self.assertIn(by_project, tracked)
        self.assertIn(by_customer, tracked)
        self.assertNotIn(unrelated, tracked)
