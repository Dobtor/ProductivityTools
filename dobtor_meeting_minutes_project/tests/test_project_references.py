# -*- coding: utf-8 -*-
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestProjectReferences(TransactionCase):
    """專案的參考資料：筆記的專案自動列出、手動加入、解除、看不到的只計數。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': 'P'})
        cls.other = cls.env['project.project'].create({'name': 'Q'})
        cls.plan = cls.env['note.note'].create({'name': '專案計畫', 'memo': '<p>x</p>', 'project_id': cls.project.id})
        cls.loose = cls.env['note.note'].create({'name': '外部文件', 'memo': '<p>y</p>'})

    def test_auto_and_manual(self):
        self.assertEqual(self.project.note_ids, self.plan, '筆記的專案指到這裡就自動列出')
        self.project.note_ids = [(4, self.loose.id)]
        self.assertEqual(self.project.manual_note_ids, self.loose, '手動加的另外存')
        self.assertEqual(self.project.note_ids, self.plan | self.loose)
        self.assertEqual(self.project.note_count, 2)
        self.assertFalse(self.other.note_ids)

    def test_unlink_manual_and_auto(self):
        self.project.note_ids = [(4, self.loose.id)]
        self.project.note_ids = [(3, self.loose.id)]
        self.assertFalse(self.project.manual_note_ids)
        self.assertEqual(self.loose.project_id.id, False)
        self.project.note_ids = [(3, self.plan.id)]
        self.assertFalse(self.plan.project_id, '解除自動列出的＝清空筆記的專案')
        self.assertFalse(self.project.note_ids)

    def test_unlink_auto_without_write_access(self):
        user = new_test_user(self.env, 'pm_ref', groups='base.group_user,project.group_project_manager')
        theirs = self.env['note.note'].with_user(user).create({'name': '我的', 'memo': '<p>m</p>', 'project_id': self.project.id})
        other_user = new_test_user(self.env, 'pm_ref2', groups='base.group_user,project.group_project_manager')
        proj = self.project.with_user(other_user)
        if theirs not in proj.note_ids:
            self.skipTest('this database lets every user read every note')
        with self.assertRaises(UserError):
            proj.note_ids = [(3, theirs.id)]

    def test_hidden_count(self):
        gone = self.env['note.note'].create({'name': '封存', 'memo': '<p>z</p>', 'project_id': self.project.id})
        gone.active = False
        self.project.invalidate_recordset()
        self.assertEqual(self.project.note_ids, self.plan)
        self.assertEqual(self.project.note_hidden_count, 1)

    def test_stat_action(self):
        action = self.project.action_view_notes()
        self.assertEqual(action['domain'], [('id', 'in', [self.plan.id])])
