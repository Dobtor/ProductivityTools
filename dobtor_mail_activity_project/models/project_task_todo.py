# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _project_todo_domain(self):
        """未完成待辦的共用條件：任務的未完成數、專案的下一步、步驟能否完成都用這一份。

        完成／取消／併入的待辦都會封存；另外比對日期欄位，避免被單獨取消封存的舊資料算進來。
        """
        domain = [
            ('active', '=', True),
            ('done_date', '=', False),
            ('cancel_date', '=', False),
            ('merged_into_id', '=', False),
        ]
        # 提報（裝了服務支援時）也是 mail.activity，但不是專案的待辦
        if 'is_helpdesk' in self._fields:
            domain.append(('is_helpdesk', '=', False))
        return domain


class ProjectTask(models.Model):
    _inherit = 'project.task'

    open_activity_count = fields.Integer(
        string='Open To-dos', compute='_compute_open_activity_count',
        help='To-dos still to be done on this task and its sub-tasks.')

    @api.depends('child_ids')
    def _compute_open_activity_count(self):
        """範圍同「相關待辦」（含子任務、依使用者權限），但只算未完成；整批一次查，清單不會逐列查詢。"""
        counts = dict.fromkeys(self.ids, 0)
        if counts:
            tree = self.with_context(active_test=False).search([('id', 'child_of', self.ids)])
            groups = self.env['mail.activity']._read_group(
                [('res_model', '=', 'project.task'), ('res_id', 'in', tree.ids)]
                + self.env['mail.activity']._project_todo_domain(),
                ['res_id'], ['__count'])
            parents = {task.id: task.parent_id.id for task in tree}
            for task_id, count in groups:
                # 往上加到每一層上層任務（seen 防資料異常的循環）
                seen = set()
                while task_id and task_id not in seen:
                    seen.add(task_id)
                    if task_id in counts:
                        counts[task_id] += count
                    task_id = parents.get(task_id)
        for task in self:
            task.open_activity_count = counts.get(task._origin.id, 0)

    def action_create_activity_on_selection(self):
        """任務清單勾選後「新增待辦」：一筆沿用任務表單的動作，多筆就各建一件。"""
        if len(self) == 1:
            return self.action_create_related_activity()
        partners = {(task.partner_id or task.project_id.partner_id).id for task in self}
        return {
            'type': 'ir.actions.act_window',
            'name': _('New Activity'),
            'res_model': 'mail.activity.create.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'active_model': 'project.task',
                'active_id': self[:1].id,
                'active_ids': self.ids,
                'default_partner_id': partners.pop() if len(partners) == 1 else False,
            },
        }
