# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests import Form
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMeetingCrm(TransactionCase):
    """會議記錄 → 商機：會議產生的待辦工時算在商機的售前成本，成交時跟著搬。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.dobtor_activity_timesheet_enabled = True
        cls.presales = cls.env['project.project'].create({
            'name': '售前', 'allow_timesheets': True})
        cls.team = cls.env['crm.team'].create({
            'name': '業務一部', 'presales_project_id': cls.presales.id})
        cls.acme = cls.env['res.partner'].create({'name': 'ACME', 'is_company': True})
        cls.acme_contact = cls.env['res.partner'].create({
            'name': 'ACME 窗口', 'parent_id': cls.acme.id})
        cls.lead = cls.env['crm.lead'].create({
            'name': 'ACME 導入案', 'type': 'opportunity',
            'partner_id': cls.acme.id, 'team_id': cls.team.id})
        groups = [cls.env.ref('base.group_user').id,
                  cls.env.ref('hr_timesheet.group_hr_timesheet_user').id,
                  cls.env.ref('dobtor_mail_activity.group_activity_user').id]
        cls.user = cls.env['res.users'].create({
            'name': '顧問', 'login': 'mm_crm_user', 'groups_id': [(6, 0, groups)]})
        cls.env['hr.employee'].create({
            'name': '顧問', 'user_id': cls.user.id, 'hourly_cost': 400.0})

    def _meeting(self):
        event = self.env['calendar.event'].create({
            'name': '需求訪談', 'start': '2026-12-01 02:00:00', 'stop': '2026-12-01 03:00:00',
            'partner_ids': [(6, 0, self.acme_contact.ids)],
        })
        return self.env['note.note'].create({
            'memo': '<p>m</p>', 'note_type': 'meeting',
            'calendar_event_ids': [(6, 0, event.ids)],
        })

    def test_meeting_links_open_opportunity(self):
        note = self._meeting()
        self.assertEqual(note.lead_id, self.lead)
        self.assertEqual(note.project_id, self.presales, '洽談中：會議專案＝團隊售前專案')

    def test_won_opportunity_not_linked(self):
        won = self.env['crm.stage'].search([('is_won', '=', True)], limit=1) \
            or self.env['crm.stage'].create({'name': '成交', 'is_won': True})
        self.lead.stage_id = won
        self.assertFalse(self._meeting().lead_id)

    def test_wizard_targets_opportunity(self):
        note = self._meeting()
        wizard = self.env['mail.activity.create.wizard'].with_context(
            default_note_id=note.id, default_target_required=True).create({'summary': '寄報價'})
        self.assertEqual(wizard.target_ref, self.lead)
        self.assertEqual(wizard.partner_id, self.acme)
        activity = self.env['mail.activity'].browse(
            wizard.action_create_todo()['infos']['activity_id'])
        self.assertEqual(activity.lead_id, self.lead)

    def test_presales_time_from_meeting_moves_on_win(self):
        """端到端：會議記錄內建的待辦（關聯文件是會議記錄）記工時 → 算商機售前成本
        → 商機建立自己的專案 → 工時搬到交付專案、會議專案跟著換。"""
        note = self._meeting()
        activity = self.env['mail.activity'].create({
            'summary': '整理需求', 'date_deadline': date.today(), 'user_id': self.user.id,
            'note_id': note.id,
            'res_model_id': self.env['ir.model']._get_id('note.note'), 'res_id': note.id,
        })
        self.assertEqual(activity.lead_id, self.lead)
        self.assertEqual(activity.project_id, self.presales)
        self.assertEqual(activity.partner_id, self.acme)
        self.env['mail.activity.done.wizard'].with_user(self.user).create({
            'activity_id': activity.id, 'actual_hours': 3.0,
        }).action_log_and_continue()
        ts = activity.timesheet_ids
        self.assertEqual((ts.project_id, ts.lead_id), (self.presales, self.lead))
        self.lead.invalidate_recordset()
        self.assertEqual(self.lead.presales_hours, 3.0)

        self.lead.action_create_project_from_lead()
        delivery = self.lead.project_id
        self.assertEqual(ts.project_id, delivery)
        self.assertEqual(activity.project_id, delivery)
        self.assertEqual(note.project_id, delivery)

    def test_onchange_on_existing_meeting(self):
        """網頁編輯既有會議記錄的 onchange：關聯記錄是 NewId，搜尋不可出錯（正式機 12/02 錯誤）"""
        note = self._meeting()
        with Form(note) as form:
            form.customer_partner_ids.add(self.acme)
        self.assertEqual(note.lead_id, self.lead)
        self.assertEqual(note.project_id, self.presales)
        with Form(note) as form:
            form.customer_partner_ids.clear()
            form.customer_partner_ids.add(self.acme)
            self.assertEqual(form.lead_id, self.lead)
