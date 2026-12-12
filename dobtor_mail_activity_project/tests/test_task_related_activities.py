# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestTaskRelatedActivities(TransactionCase):
    """任務的相關待辦：含子任務、含已完成的；建立相關待辦走建立精靈掛在任務上。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': '客戶', 'is_company': True})
        cls.project = cls.env['project.project'].create({'name': 'P', 'partner_id': cls.partner.id})
        cls.parent = cls.env['project.task'].create({'name': '1.1', 'project_id': cls.project.id})
        cls.child = cls.env['project.task'].create({'name': '1.1.1', 'project_id': cls.project.id,
                                                    'parent_id': cls.parent.id})
        cls.other = cls.env['project.task'].create({'name': '9', 'project_id': cls.project.id})
        cls.model_id = cls.env['ir.model']._get_id('project.task')

    def _todo(self, task, summary):
        return self.env['mail.activity'].create({
            'res_model_id': self.model_id, 'res_id': task.id, 'summary': summary, 'user_id': self.env.uid})

    def test_includes_subtasks_and_done(self):
        a = self._todo(self.parent, 'A')
        b = self._todo(self.child, 'B')
        c = self._todo(self.other, 'C')
        b.action_done()
        self.parent.invalidate_recordset()
        related = self.parent.related_activity_ids
        self.assertIn(a, related)
        self.assertIn(b.with_context(active_test=False), related.with_context(active_test=False), '完成的也列')
        self.assertNotIn(c, related)
        self.assertEqual(self.parent.related_activity_count, 2)
        self.child.invalidate_recordset()
        self.assertEqual(self.child.related_activity_count, 1, '子任務只看自己的')

    def test_create_action_targets_task(self):
        action = self.parent.action_create_related_activity()
        self.assertEqual(action['res_model'], 'mail.activity.create.wizard')
        ctx = action['context']
        self.assertEqual((ctx['active_model'], ctx['active_id']), ('project.task', self.parent.id))
        self.assertEqual(ctx['default_partner_id'], self.partner.id, '任務沒客戶時用專案客戶')
