# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestTaskReferences(TransactionCase):
    """任務的參考資料：手動加入、待辦帶入、看不到的筆記只計數。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': 'P'})
        cls.task = cls.env['project.task'].create({'name': 'T', 'project_id': cls.project.id})
        cls.note = cls.env['note.note'].create({'memo': '<p>設計筆記</p>', 'name': '設計筆記'})

    def test_manual_link_and_count(self):
        self.task.note_ids = [(4, self.note.id)]
        self.assertEqual(self.task.note_count, 1)
        self.assertEqual(self.task.note_hidden_count, 0)
        action = self.task.action_view_notes()
        self.assertEqual(action['domain'], [('id', 'in', [self.note.id])])

    def test_todo_on_task_links_its_note(self):
        self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('project.task'),
            'res_id': self.task.id,
            'summary': '寫規格',
            'note_id': self.note.id,
            'user_id': self.env.uid,
        })
        self.assertIn(self.note, self.task.note_ids, '待辦的來源筆記自動加進任務')

    def test_todo_note_added_later(self):
        act = self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('project.task'),
            'res_id': self.task.id, 'summary': 'x', 'user_id': self.env.uid,
        })
        self.assertFalse(self.task.note_ids)
        act.note_ids = [(4, self.note.id)]
        self.assertIn(self.note, self.task.note_ids)
        act.note_ids = [(5, 0, 0)]
        self.assertIn(self.note, self.task.note_ids, '只加不刪')

    def test_todo_on_other_model_untouched(self):
        self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('project.project'),
            'res_id': self.project.id, 'summary': 'x', 'note_id': self.note.id,
            'user_id': self.env.uid,
        })
        self.assertFalse(self.task.note_ids)

    def test_hidden_count(self):
        """看不到的筆記（此處用封存模擬不可見）不列出，只計數。"""
        gone = self.env['note.note'].create({'memo': '<p>舊</p>', 'name': '舊'})
        self.task.note_ids = [(4, self.note.id), (4, gone.id)]
        gone.active = False
        self.task.invalidate_recordset()
        self.assertEqual(self.task.note_ids, self.note)
        self.assertEqual(self.task.note_count, 1)
        self.assertEqual(self.task.note_hidden_count, 1)
