# -*- coding: utf-8 -*-
# Copyright 2026 Dobtor Systems Integration — License LGPL-3
"""沒有 BPM 簽核群組的同仁完成一般待辦，不會因為完成 hook 找簽核連結而 AccessError。"""
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestDoneWithoutApprovalGroup(TransactionCase):

    def test_plain_user_completes_ordinary_todo(self):
        user = new_test_user(self.env, login='plain_done_user', groups='base.group_user')
        self.assertFalse(user.has_group('dobtor_approval.group_bpmn_approval_user'))
        partner = self.env['res.partner'].create({'name': 'Done Target'})
        act = self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('res.partner'),
            'res_id': partner.id,
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
            'summary': 'plain todo',
            'user_id': user.id,
        })
        act.with_user(user).action_feedback(feedback='done')
        self.assertFalse(act.exists().filtered('active'))
