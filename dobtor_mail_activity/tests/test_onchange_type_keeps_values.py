# -*- coding: utf-8 -*-
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOnchangeTypeKeepsValues(TransactionCase):
    """已建立的待辦改安排動作：負責人、標題、截止日期、備註保留原值（使用者 12/08）。"""

    def test_change_type_keeps_assignee(self):
        other = self.env['res.users'].create({'name': 'Other Agent', 'login': 'other_agent_onchange',
                                              'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        call = self.env.ref('mail.mail_activity_data_call')
        todo = self.env['mail.activity'].create({
            'summary': 'Keep me', 'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
            'res_model_id': self.env['ir.model']._get_id('res.partner'), 'res_id': self.env.user.partner_id.id,
            'user_id': other.id, 'date_deadline': fields.Date.today(), 'note': '<p>original</p>'})
        # 畫面上的 onchange 作用在「以既有記錄為來源」的新記錄上
        rec = todo.new(origin=todo)
        rec.activity_type_id = call
        rec._onchange_activity_type_id()
        self.assertEqual(rec.user_id, other)
        self.assertEqual(rec.summary, 'Keep me')
        self.assertIn('original', str(rec.note))
        # 新建的待辦照原生帶入預設負責人
        fresh = self.env['mail.activity'].new({'activity_type_id': call.id})
        fresh._onchange_activity_type_id()
        self.assertEqual(fresh.user_id, call.default_user_id or self.env.user)
