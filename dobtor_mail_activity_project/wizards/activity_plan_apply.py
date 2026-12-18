# -*- coding: utf-8 -*-
"""在單一步驟套用交辦範本：預覽待辦，可取消、改人、改日期。"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import clean_context

from .project_template_apply import SourceAccessMixin, lock_row


class ActivityPlanApply(SourceAccessMixin, models.TransientModel):
    _name = 'dobtor.activity.plan.apply'
    _description = 'Apply To-do Template'

    task_id = fields.Many2one('project.task', string='Step', required=True, readonly=True, ondelete='cascade')
    plan_id = fields.Many2one(
        'mail.activity.plan', string='To-do Template', domain="[('res_model', '=', 'project.task')]",
        ondelete='cascade')
    date_start = fields.Date(string='Start From', required=True, default=fields.Date.context_today)
    line_ids = fields.One2many(
        'dobtor.activity.plan.apply.line', 'wizard_id', string='To-dos',
        compute='_compute_line_ids', compute_sudo=False, store=True, readonly=False)
    applied = fields.Boolean()

    @api.depends('plan_id', 'task_id')
    def _compute_line_ids(self):
        for wizard in self:
            names = wizard.task_id._step_todo_names() if wizard.task_id else set()
            commands = [fields.Command.clear()]
            for template in wizard.plan_id.template_ids:
                summary = template.summary or template.activity_type_id.name
                commands.append(fields.Command.create({
                    'template_id': template.id,
                    'summary': summary,
                    'user_id': wizard.task_id._step_todo_user(template).id,
                    'urgency': template.urgency or 'standard',
                    'exists': summary in names,
                    'selected': summary not in names,
                }))
            wizard.line_ids = commands

    def action_apply(self):
        self.ensure_one()
        self = self.with_context(clean_context(self.env.context))
        task = self.task_id
        task.check_access('write')
        lock_row(task)
        if self.applied:
            # 連按兩次：第一次已經建立好了
            return {'type': 'ir.actions.act_window_close'}
        selected = self.line_ids.filtered('selected')
        if not selected:
            raise UserError(_('Select at least one to-do.'))
        # 視窗開著時可能已由別人或另一個視窗建立。開窗時就標示「已經有」而仍勾選的，是使用者要再建一件
        names = task._step_todo_names()
        lines = selected.filtered(lambda line: line.summary not in names or line.exists)
        if not lines:
            raise UserError(_('These to-dos have already been created.'))
        self.applied = True
        task._step_create_todos([{
            'template': line.template_id, 'summary': line.summary, 'user': line.user_id,
            'deadline': line.date_deadline, 'urgency': line.urgency} for line in lines])
        if not task.activity_plan_id:
            task.activity_plan_id = self.plan_id
        # 手動套過就算套過（不論哪一份範本），輪到這一步時不再自動建立
        task.todo_applied = True
        return {'type': 'ir.actions.act_window_close'}


class ActivityPlanApplyLine(SourceAccessMixin, models.TransientModel):
    _name = 'dobtor.activity.plan.apply.line'
    _description = 'Apply To-do Template Line'
    _order = 'id'

    wizard_id = fields.Many2one('dobtor.activity.plan.apply', required=True, ondelete='cascade')
    template_id = fields.Many2one('mail.activity.plan.template', required=True, ondelete='cascade')
    selected = fields.Boolean(string='Create')
    exists = fields.Boolean(string='Already There')
    summary = fields.Char(string='To-do', required=True)
    user_id = fields.Many2one('res.users', string='Assignee', domain=[('share', '=', False)])
    date_deadline = fields.Date(
        string='Due Date', required=True, compute='_compute_date_deadline', compute_sudo=False,
        store=True, readonly=False, precompute=True)
    urgency = fields.Selection([
        ('urgent', 'Urgent'),
        ('standard', 'Standard'),
        ('flexible', 'Flexible'),
    ], string='Urgency', default='standard', required=True)

    @api.depends('wizard_id.date_start', 'template_id')
    def _compute_date_deadline(self):
        for line in self:
            task, start = line.wizard_id.task_id, line.wizard_id.date_start
            if task and start and line.template_id:
                line.date_deadline = task._step_todo_deadline(line.template_id, start)
            elif not line.date_deadline:
                line.date_deadline = fields.Date.context_today(line)
