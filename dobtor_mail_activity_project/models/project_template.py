# -*- coding: utf-8 -*-
"""步驟範本：一次帶出專案的步驟（任務）、里程碑與待辦。步驟內容取自交辦範本（活動計畫）。"""
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.osv import expression


class ProjectTemplate(models.Model):
    _name = 'dobtor.project.template'
    _description = 'Step Template'
    _order = 'project_type_id, is_default desc, name, id'

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    project_type_id = fields.Many2one(
        'dobtor.project.type', string='Project Type', index=True, ondelete='restrict',
        help='Leave empty to offer the template on every project.')
    is_default = fields.Boolean(
        string='Default', copy=False, help='Suggested first for projects of this type.')
    note = fields.Text(string='When to Use')
    line_ids = fields.One2many('dobtor.project.template.line', 'template_id', string='Steps', copy=True)
    step_count = fields.Integer(string='Step Count', compute='_compute_counts')
    todo_count = fields.Integer(string='To-dos', compute='_compute_counts')

    @api.depends('line_ids.todo_count')
    def _compute_counts(self):
        for template in self:
            template.step_count = len(template.line_ids)
            template.todo_count = sum(template.line_ids.mapped('todo_count'))

    @api.constrains('is_default', 'project_type_id', 'active')
    def _check_single_default(self):
        for template in self.filtered(lambda t: t.is_default and t.active):
            other = self.search([
                ('is_default', '=', True), ('id', '!=', template.id),
                ('project_type_id', '=', template.project_type_id.id)], limit=1)
            if other:
                raise ValidationError(_(
                    '"%(name)s" is already the default template of this project type. '
                    'Only one default is allowed.', name=other.name))

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for template, vals in zip(self, vals_list):
                vals['name'] = _('%s (copy)', template.name)
        return vals_list


class ProjectTemplateLine(models.Model):
    _name = 'dobtor.project.template.line'
    _description = 'Step Template Line'
    _order = 'sequence, id'
    _rec_name = 'plan_id'

    template_id = fields.Many2one('dobtor.project.template', required=True, index=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    plan_id = fields.Many2one(
        'mail.activity.plan', string='Step', required=True, index=True, ondelete='restrict',
        domain="[('res_model', '=', 'project.task')]")
    milestone_name = fields.Char(string='Milestone', help='Steps with the same name share one milestone.')
    basis = fields.Selection([
        ('start', 'Project start'),
        ('prev', 'Previous step completed'),
    ], string='Counted From', default='prev', required=True)
    offset_days = fields.Integer(string='Working Days After', default=1)
    step_role = fields.Selection(related='plan_id.step_role')
    duration_days = fields.Integer(related='plan_id.duration_days')
    todo_count = fields.Integer(string='To-dos', related='plan_id.steps_count')

    _sql_constraints = [
        ('check_offset_days', 'CHECK(offset_days >= 0)', 'The number of working days cannot be negative.'),
    ]

    @api.constrains('plan_id')
    def _check_plan_model(self):
        if self.filtered(lambda line: line.plan_id.res_model != 'project.task'):
            raise ValidationError(_('Only to-do templates for tasks can be used as steps.'))


class MailActivityPlan(models.Model):
    _inherit = 'mail.activity.plan'

    project_template_ids = fields.Many2many(
        'dobtor.project.template', string='Used in Step Templates', compute='_compute_project_template_ids')

    def _compute_project_template_ids(self):
        by_plan = defaultdict(lambda: self.env['dobtor.project.template'])
        for plan, templates in self.env['dobtor.project.template.line']._read_group(
                [('plan_id', 'in', self.ids)], ['plan_id'], ['template_id:recordset']):
            by_plan[plan.id] = templates
        for plan in self:
            plan.project_template_ids = by_plan[plan._origin.id]

    @api.constrains('res_model')
    def _check_res_model_used_as_step(self):
        self.env['dobtor.project.template.line'].search([('plan_id', 'in', self.ids)])._check_plan_model()

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used_in_template(self):
        # 資料庫的 restrict 只會顯示技術訊息，這裡說明是哪些範本在用；停用的範本也算
        used = self.with_context(active_test=False).project_template_ids
        if used:
            raise UserError(_(
                'This to-do template is used in these step templates: %(names)s. '
                'Archive it or remove it from them first.', names=', '.join(used.mapped('name'))))


class ProjectType(models.Model):
    _inherit = 'dobtor.project.type'

    template_ids = fields.One2many('dobtor.project.template', 'project_type_id', string='Step Templates')

    def _available_templates(self):
        """這個類型可以套用的步驟範本，依建議順序：本類型的預設、本類型、同分類的預設、同分類、通用（不分類型）的。

        細分的類型（例如「親屬買賣」）不必各自有範本，同分類（「買賣移轉」）的範本都能用。
        """
        Template = self.env['dobtor.project.template']
        domain = [('project_type_id', '=', False)]
        if self:
            self.ensure_one()
            domain = expression.OR([domain, [('project_type_id', '=', self.id)]])
            if self.category_id:
                domain = expression.OR([domain, [('project_type_id.category_id', '=', self.category_id.id)]])
        rank = {'own': 0, 'group': 1, 'general': 2}

        def key(template):
            kind = 'general' if not template.project_type_id else 'own' if template.project_type_id == self else 'group'
            return (rank[kind], not template.is_default, template.project_type_id.sequence, template.name)
        return Template.search(domain).sorted(key)


class ProjectProject(models.Model):
    _inherit = 'project.project'

    step_template_available = fields.Boolean(compute='_compute_step_template_available')

    @api.depends('project_type_id', 'project_type_id.category_id')
    def _compute_step_template_available(self):
        """有可用的步驟範本才顯示相關按鈕，沒用到的公司畫面不變。"""
        available = {}
        for project in self:
            project_type = project.project_type_id
            if project_type not in available:
                available[project_type] = bool(project_type._available_templates())
            project.step_template_available = available[project_type]

    # ===== 存成範本 =====

    def action_save_as_template(self):
        """把辦得順的專案存成步驟範本：步驟已有交辦範本的沿用，沒有的由步驟名稱與待辦建立。"""
        self.ensure_one()
        steps = self._step_tasks()
        if not steps:
            raise UserError(_('This project has no steps yet, so it cannot be saved as a template.'))
        commands, project_start, prev_end = [], False, False
        for step in steps:
            start, end = self._step_dates(step, prev_end)
            project_start = project_start or start
            if not prev_end:
                basis, offset = 'start', 0
            elif start > prev_end:
                basis, offset = 'prev', self._workday_diff(prev_end, start)
            else:
                # 和前一步同時進行，間隔不可能是負數 → 改從開始日算
                basis, offset = 'start', self._workday_diff(project_start, start)
            plan = step.activity_plan_id or self.env['mail.activity.plan'].create(self._prepare_step_plan(step, start, end))
            commands.append(fields.Command.create({
                'sequence': (len(commands) + 1) * 10,
                'plan_id': plan.id,
                'milestone_name': step.milestone_id.name,
                'basis': basis,
                'offset_days': offset,
            }))
            prev_end = end
        name = self.project_type_id.name or _('Step Template')
        if self.privacy_visibility != 'followers':
            # 範本所有同仁都看得到：僅受邀者可見的專案不可把編號或名稱寫進去
            name = _('%(type)s (saved from %(project)s)', type=name, project=self.project_ref or self.name)
        template = self.env['dobtor.project.template'].create({
            'name': name,
            'project_type_id': self.project_type_id.id,
            'line_ids': commands,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Step Template'),
            'res_model': template._name,
            'res_id': template.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    def _step_dates(self, step, prev_end=False):
        """步驟的開始與完成日（使用者時區）。沒有開始日（未裝甘特圖）時接在前一步之後。"""
        def local(value):
            return value and fields.Date.context_today(step, value)

        end = local(step._step_due())
        start = local(step['date_start'] if 'date_start' in step._fields else False) or (
            self._workday_add(prev_end, 1) if prev_end else self.date_start or local(step.create_date))
        end = end or start
        return min(start, end), end

    def _prepare_step_plan(self, step, start, end):
        """由步驟與它的待辦（含已完成，不含取消、合併與提報）組成新的交辦範本。"""
        manager, assistant = self._step_role_user('manager'), self._step_role_user('assistant')
        step_role = ('manager' if manager & step.user_ids else 'assistant' if assistant & step.user_ids else False)
        Activity = self.env['mail.activity'].with_context(active_test=False)
        domain = [('res_model', '=', 'project.task'), ('res_id', '=', step.id),
                  ('activity_status', 'not in', ('cancelled', 'merged'))]
        if 'is_helpdesk' in Activity._fields:
            domain.append(('is_helpdesk', '=', False))
        templates = []
        for todo in Activity.search(domain, order='date_deadline, sequence, id'):
            vals = {
                'sequence': (len(templates) + 1) * 10,
                'activity_type_id': todo.activity_type_id.id or self.env.ref('mail.mail_activity_data_todo').id,
                'summary': todo.summary or todo.activity_type_id.name,
                'note': todo.note,
                'urgency': todo.urgency,
                'delay_count': self._workday_diff(start, todo.date_deadline) if todo.date_deadline else 0,
                'delay_unit': 'workdays',
                'delay_from': 'after_plan_date',
                # 沒有負責人的待辦照步驟的負責角色分派
                'responsible_type': 'project_assistant' if step_role == 'assistant' else 'project_manager',
            }
            if todo.user_id and todo.user_id == manager:
                vals['responsible_type'] = 'project_manager'
            elif todo.user_id and todo.user_id == assistant:
                vals['responsible_type'] = 'project_assistant'
            elif todo.user_id.active:
                vals.update(responsible_type='other', responsible_id=todo.user_id.id)
            templates.append(fields.Command.create(vals))
        return {
            'name': step.name,
            'res_model': 'project.task',
            'company_id': self.company_id.id,
            'step_role': step_role,
            'duration_days': self._workday_diff(start, end) + 1,
            'step_note': step.description,
            'template_ids': templates,
        }
