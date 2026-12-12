# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class ProjectTask(models.Model):
    """任務的「相關待辦」：和提報同樣的用語、同樣的清單。

    列出掛在這個任務（含子任務）上的待辦，含已完成的（完成的待辦會封存，chatter 看不到）。
    父任務一眼看到底下所有待辦，例如「1.1 安全底座」看得到 1.1.1～1.1.3 的待辦。
    依目前使用者的權限查：看不到的待辦不列。
    """
    _inherit = 'project.task'

    related_activity_ids = fields.Many2many(
        'mail.activity', string='Related To-dos', compute='_compute_related_activities')
    related_activity_count = fields.Integer(
        string='Related To-do Count', compute='_compute_related_activities')

    def _related_activity_domain(self):
        self.ensure_one()
        tasks = self.with_context(active_test=False).search([('id', 'child_of', self.id)])
        domain = [('res_model', '=', 'project.task'), ('res_id', 'in', tasks.ids)]
        # 提報（裝了議題追蹤時）另有「相關提報」統計按鈕，這裡只列待辦
        if 'is_helpdesk' in self.env['mail.activity']._fields:
            domain.append(('is_helpdesk', '=', False))
        return domain

    @api.depends('child_ids')
    def _compute_related_activities(self):
        Activity = self.env['mail.activity'].with_context(active_test=False)
        for task in self:
            if not task.id:
                task.related_activity_ids = False
                task.related_activity_count = 0
                continue
            activities = Activity.search(task._related_activity_domain(), order='sequence, id')
            task.related_activity_ids = activities
            task.related_activity_count = len(activities)

    def action_create_related_activity(self):
        """建立相關待辦：走建立待辦精靈，掛在這個任務上（和提報、待辦表單同一個精靈）。"""
        self.ensure_one()
        last = max(self.related_activity_ids.mapped('sequence') or [0])
        return {
            'type': 'ir.actions.act_window',
            'name': _('New Activity'),
            'res_model': 'mail.activity.create.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'active_model': 'project.task',
                'active_id': self.id,
                'active_ids': [self.id],
                'default_partner_id': (self.partner_id or self.project_id.partner_id).id or False,
                'default_sequence': last + 10,
            },
        }
