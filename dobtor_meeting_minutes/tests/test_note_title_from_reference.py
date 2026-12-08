# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestNoteTitleFromReference(TransactionCase):
    """加入第一筆參考資料：標題空白或仍是預設 → 帶入筆記標題；已打好的不改；已建立的待辦不改（使用者 12/08）。"""

    def setUp(self):
        super().setUp()
        self.note = self.env['note.note'].create({'name': '0908 沃盛週會'})
        self.todo_type = self.env.ref('mail.mail_activity_data_todo')
        self.Wizard = self.env['mail.activity.create.wizard']

    def test_wizard_empty_title_takes_note_title(self):
        wiz = self.Wizard.new({'activity_type_id': self.todo_type.id, 'summary': False})
        wiz.note_ids = self.note
        wiz._onchange_note_ids_title()
        self.assertEqual(wiz.summary, '0908 沃盛週會')

    def test_wizard_typed_title_kept(self):
        wiz = self.Wizard.new({'activity_type_id': self.todo_type.id, 'summary': '月結單加上房東電話'})
        wiz.note_ids = self.note
        wiz._onchange_note_ids_title()
        self.assertEqual(wiz.summary, '月結單加上房東電話')

    def test_wizard_default_type_title_replaced(self):
        atype = self.env['mail.activity.type'].create({'name': 'Type with default', 'summary': 'Default title'})
        wiz = self.Wizard.new({'activity_type_id': atype.id, 'summary': 'Default title'})
        wiz.note_ids = self.note
        wiz._onchange_note_ids_title()
        self.assertEqual(wiz.summary, '0908 沃盛週會')

    def test_existing_activity_title_kept(self):
        act = self.env['mail.activity'].create({
            'summary': 'Keep', 'activity_type_id': self.todo_type.id,
            'res_model_id': self.env['ir.model']._get_id('res.partner'), 'res_id': self.env.user.partner_id.id,
            'user_id': self.env.user.id})
        rec = act.new(origin=act)
        rec.summary = False
        rec.note_ids = self.note
        rec._onchange_note_ids_title()
        self.assertFalse(rec.summary, 'existing activity: no automatic title')
