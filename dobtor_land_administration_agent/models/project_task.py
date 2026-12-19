# -*- coding: utf-8 -*-
"""步驟＝project.task 的第一層任務。"""
from odoo import _, api, fields, models


class ProjectTask(models.Model):
    _inherit = 'project.task'

    # 甘特圖用 date_end、沒裝用 date_deadline，畫面上只有一個只顯示日期的「預定完成」
    step_due_date = fields.Date(
        string='Planned Completion', compute='_compute_step_due_date', inverse='_inverse_step_due_date')

    @api.depends(lambda self: ['date_deadline', self._step_due_field()])
    def _compute_step_due_date(self):
        for task in self:
            due = task._step_due()
            task.step_due_date = due and fields.Date.context_today(task, due)

    def _inverse_step_due_date(self):
        for task in self:
            day, project = task.step_due_date, task.project_id
            vals = {task._step_due_field(): project._step_datetime(day, 18) if day else False}
            if day and 'date_start' in task._fields and task.date_start and task.date_start > vals['date_end']:
                # 提前到開始日之前時，開始日一起往前，否則長條會反過來
                vals['date_start'] = project._step_datetime(day, 9)
            task.write(vals)

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type in ('list', 'kanban') and view in [
                self.env.ref('dobtor_land_administration_agent.step_view_%s%s' % (view_type, suffix), raise_if_not_found=False)
                for suffix in ('', '_all')]:
            # 排序欄位要存在資料庫，依有沒有甘特圖決定
            arch.set('default_order', '%s, sequence, id' % self._step_due_field())
        return arch, view

    def _creation_message(self):
        # 沒有案件的是個人待辦，不是步驟
        return _("Step added") if self.project_id else super()._creation_message()

    def action_open_all_settings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Step Settings'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('dobtor_land_administration_agent.step_view_form_settings').id, 'form')],
        }
