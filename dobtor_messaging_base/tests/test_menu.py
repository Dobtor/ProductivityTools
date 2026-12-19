# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestMessagingMenu(TransactionCase):

    def test_menu_is_under_discuss(self):
        root = self.env.ref('dobtor_messaging_base.menu_messaging_root')
        self.assertEqual(root.parent_id, self.env.ref('mail.menu_root_discuss'))
        accounts = self.env.ref('dobtor_messaging_base.menu_messaging_accounts')
        Menu = self.env['ir.ui.menu']
        manager = new_test_user(
            self.env, 'messaging_boss', groups='base.group_user,dobtor_messaging_base.group_messaging_manager')
        employee = new_test_user(self.env, 'messaging_staff', groups='base.group_user')
        self.assertIn(accounts.id, Menu.with_user(manager)._visible_menu_ids())
        self.assertNotIn(root.id, Menu.with_user(employee)._visible_menu_ids(), '移動後仍只有訊息管理者看得到')
