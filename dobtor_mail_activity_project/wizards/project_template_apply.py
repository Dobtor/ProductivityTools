# -*- coding: utf-8 -*-
"""套用步驟範本：預覽步驟、人員、日期，可勾選與修改，一次建立任務、里程碑、先後關係與待辦。"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import clean_context

# 視窗可能指到的單據；值由網頁端送來，使用前都要以使用者本人的權限檢查
SOURCE_MODELS = (
    'project.project', 'project.task', 'dobtor.project.template.apply', 'dobtor.activity.plan.apply')


def lock_row(record):
    """鎖住一筆記錄到交易結束。用 UPDATE 而不是 SELECT FOR UPDATE：同時執行的另一個交易會因資料列已變更而
    整個重試，重試時才看得到這邊剛建立的資料。"""
    record.env.flush_all()
    record.env.cr.execute('UPDATE "%s" SET id = id WHERE id = %%s' % record._table, [record.id])
    record.env.invalidate_all()


class SourceAccessMixin:
    """套用視窗的來源檢查（一般 Python 類別，不是 Odoo 模型）。

    多對一的名稱、儲存的計算欄位，Odoo 都以 sudo 取得，沒有檢查的話填一個編號就能讀出看不到的專案。
    onchange 不經過 create，也不檢查模型的存取權限，所以要另外擋。
    """

    def _source_ids(self, values, found=None):
        """收集 values（含明細與上層）指到的單據：{模型: {編號}}。"""
        found = {} if found is None else found
        for name, value in values.items():
            field = self._fields.get(name)
            if not field or not value:
                continue
            if field.type == 'many2one' and field.comodel_name in SOURCE_MODELS:
                if isinstance(value, dict):
                    self.env[field.comodel_name]._source_ids_of(value, found)
                    value = value.get('id')
                elif isinstance(value, (list, tuple)):
                    value = value[0]
                elif isinstance(value, models.BaseModel):
                    value = value.id
                if value:
                    found.setdefault(field.comodel_name, set()).add(int(value))
            elif field.type == 'one2many' and isinstance(value, (list, tuple)):
                for command in value:
                    if isinstance(command, (list, tuple)) and len(command) == 3 and isinstance(command[2], dict):
                        self.env[field.comodel_name]._source_ids_of(command[2], found)
        return found

    def _source_ids_of(self, values, found):
        return self._source_ids(values, found)

    def _check_sources(self, *values_list):
        for values in values_list:
            for model, ids in self._source_ids(values).items():
                records = self.env[model].browse(ids).exists()
                # 不用 check_access：開發者模式的錯誤訊息會列出記錄名稱
                if not records.has_access('read'):
                    raise AccessError(_('You are not allowed to read the selected record.'))

    def _check_context_sources(self):
        self._check_sources({
            key[len('default_'):]: value for key, value in self.env.context.items() if key.startswith('default_')})

    def _check_stored_sources(self):
        names = [name for name, field in self._fields.items()
                 if field.type == 'many2one' and field.comodel_name in SOURCE_MODELS]
        for record in self.sudo():
            self._check_sources({name: record[name].id for name in names})

    @api.model_create_multi
    def create(self, vals_list):
        self._check_context_sources()
        self._check_sources(*vals_list)
        records = super().create(vals_list)
        records._check_stored_sources()
        return records

    def write(self, vals):
        self._check_sources(vals)
        return super().write(vals)

    def onchange(self, values, field_names, fields_spec):
        self.check_access('read' if self else 'create')
        self._check_context_sources()
        self._check_sources(values)
        return super().onchange(values, field_names, fields_spec)


class ProjectTemplateApply(SourceAccessMixin, models.TransientModel):
    _name = 'dobtor.project.template.apply'
    _description = 'Apply Step Template'

    project_id = fields.Many2one('project.project', required=True, readonly=True, ondelete='cascade')
    project_type_id = fields.Many2one(related='project_id.project_type_id', related_sudo=False)
    available_template_ids = fields.Many2many('dobtor.project.template', compute='_compute_available_template_ids')
    template_id = fields.Many2one(
        'dobtor.project.template', string='Step Template', compute='_compute_template_id', compute_sudo=False, store=True, readonly=False,
        domain="[('id', 'in', available_template_ids)]")
    date_start = fields.Date(
        string='Start Date', required=True, compute='_compute_project_values', compute_sudo=False, store=True, readonly=False,
        precompute=True)
    user_id = fields.Many2one(
        'res.users', string='Project Manager', domain=[('share', '=', False)],
        compute='_compute_project_values', compute_sudo=False, store=True, readonly=False, precompute=True)
    assistant_id = fields.Many2one(
        'res.users', string='Project Assistant', domain=[('share', '=', False)],
        compute='_compute_project_values', compute_sudo=False, store=True, readonly=False, precompute=True)
    todo_mode = fields.Selection([
        ('all', 'Create the to-dos of every step now'),
        ('turn', "Create each step's to-dos when its turn comes"),
        ('none', 'Do not create to-dos'),
    ], string='To-do Templates', default='turn', required=True)
    line_ids = fields.One2many(
        'dobtor.project.template.apply.line', 'wizard_id', string='Steps',
        compute='_compute_line_ids', compute_sudo=False, store=True, readonly=False)

    @api.depends('project_id')
    def _compute_project_values(self):
        for wizard in self:
            project = wizard.project_id
            wizard.date_start = project.date_start or fields.Date.context_today(wizard)
            wizard.user_id = project.user_id
            wizard.assistant_id = project.assistant_id

    @api.depends('project_type_id')
    def _compute_available_template_ids(self):
        for wizard in self:
            wizard.available_template_ids = wizard.project_type_id._available_templates()

    @api.depends('project_id')
    def _compute_template_id(self):
        """預設帶同類型的「預設」範本；沒有的話依序找同類型、同分類、通用的。"""
        for wizard in self:
            wizard.template_id = wizard.project_type_id._available_templates()[:1]

    @api.depends('template_id', 'project_id')
    def _compute_line_ids(self):
        for wizard in self:
            lines = wizard.template_id.line_ids
            matches = wizard.project_id._match_steps([line.plan_id for line in lines]) if lines and wizard.project_id else []
            wizard.line_ids = [fields.Command.clear()] + [fields.Command.create({
                'sequence': index,
                'plan_id': line.plan_id.id,
                'milestone_name': line.milestone_name,
                'basis': line.basis,
                'offset_days': line.offset_days,
                'task_id': task.id,
                'exists': bool(task),
                'selected': not task,
            }) for index, (line, task) in enumerate(zip(lines, matches))]

    def action_apply(self):
        self.ensure_one()
        self = self.with_context(clean_context(self.env.context))
        project = self.project_id
        project.check_access('write')
        lock_row(project)
        lines = self.line_ids.sorted('sequence')
        # 重新比對一次：視窗開著時步驟可能已被別人或另一次點擊建立
        tasks = dict(zip(lines.ids, project._match_steps([line.plan_id for line in lines])))
        new_lines = lines.filtered(lambda line: line.selected and not line.exists and not tasks[line.id])
        backfill = lines.filtered(
            lambda line: line.apply_todo and tasks[line.id] and not tasks[line.id].todo_applied
            and not tasks[line.id]._is_step_done()) if self.todo_mode == 'all' else lines.browse()
        if not new_lines and not backfill:
            raise UserError(_('There is nothing to apply: no new step is selected and no to-do is missing.'))
        if new_lines.filtered(lambda line: not line.date_start or not line.date_end):
            raise UserError(_('Every selected step needs a start and an end date.'))

        self._update_project(new_lines)
        project._ensure_step_stages()
        new_tasks = self._create_steps(new_lines, tasks)
        self._create_todos(new_tasks, [(line, tasks[line.id]) for line in backfill])
        return {'type': 'ir.actions.act_window_close'}

    def _update_project(self, new_lines):
        """寫回負責人與協辦，並打開範本用得到的里程碑、先後關係。只寫有變的欄位。"""
        project = self.project_id
        vals = {name: self[name].id for name in ('user_id', 'assistant_id') if self[name] != project[name]}
        if new_lines and not project.date:
            # 沒填期間的專案，由開始日與最後一步決定；已填的不改
            start = project.date_start or self.date_start
            vals.update(date_start=start, date=max(start, *new_lines.mapped('date_end')))
        if new_lines and not project.allow_task_dependencies:
            vals['allow_task_dependencies'] = True
        if any(new_lines.mapped('milestone_name')) and not project.allow_milestones:
            vals['allow_milestones'] = True
        if vals:
            project.write(vals)

    def _get_milestones(self, new_lines):
        """{名稱: 里程碑}：同名沿用，日期取該里程碑最後一步的完成日。"""
        milestones = {m.name.strip(): m for m in self.project_id.milestone_ids.sorted('id', reverse=True)}
        ends = {}
        for line in new_lines:
            name = (line.milestone_name or '').strip()
            if name:
                ends[name] = max(ends.get(name, line.date_end), line.date_end)
        for name, end in ends.items():
            if name not in milestones:
                milestones[name] = self.env['project.milestone'].create(
                    {'name': name, 'project_id': self.project_id.id, 'deadline': end})
            elif not milestones[name].deadline or milestones[name].deadline < end:
                milestones[name].deadline = end
        return milestones

    def _prepare_step_values(self, line, milestones):
        project = self.project_id
        start, end = project._step_datetime(line.date_start, 9), project._step_datetime(line.date_end, 18)
        vals = {
            'name': line.plan_id.name,
            'project_id': project.id,
            'activity_plan_id': line.plan_id.id,
            'description': line.plan_id.step_note,
            'user_ids': [fields.Command.set(line.user_id.ids)],
            'milestone_id': milestones[line.milestone_name.strip()].id if (line.milestone_name or '').strip() else False,
            'todo_auto': self.todo_mode != 'none' and line.apply_todo,
        }
        if 'date_start' in self.env['project.task']._fields:
            vals.update(date_start=start, date_end=end, on_gantt=True)
            # 計劃工期要和日期一致，步驟被推遲時才會保留範本的天數
            hours = project._step_work_hours(start, end)
            if hours:
                vals['plan_duration'] = hours
        else:
            vals['date_deadline'] = end
        stage = project.sudo().type_ids.filtered(lambda s: s.step_state == 'todo').sorted()[:1]
        if stage:
            vals['stage_id'] = stage.id
        return vals

    def _create_steps(self, new_lines, tasks):
        """建立任務並依序建立先後關係。tasks：{明細 id: 任務}，會補上新建立的。"""
        project = self.project_id
        Task = self.env['project.task'].with_context(default_project_id=project.id)
        if not new_lines:
            return Task.browse()
        milestones = self._get_milestones(new_lines)
        created = Task.create([self._prepare_step_values(line, milestones) for line in new_lines])
        tasks.update(zip(new_lines.ids, created))
        previous = self.env['project.task']
        for line in self.line_ids.sorted('sequence'):
            task = tasks[line.id]
            # 從開始日起算的步驟與前一步同時進行，不設先後關係
            if task in created and previous and line.basis == 'prev':
                self._link_steps(previous, task)
            previous = task or previous
        if 'schedule_start' in project._fields and not project.schedule_start:
            # 沒有排程開始日的甘特圖會停在計劃模式
            project.schedule_start = min(created.mapped('date_start'))
        return created.with_env(self.env)

    def _link_steps(self, previous, task):
        if 'project.task.predecessor' in self.env:
            # 裝了甘特圖時 depend_on_ids 由前置任務同步，直接寫會被忽略
            self.env['project.task.predecessor'].create(
                {'task_id': task.id, 'parent_task_id': previous.id, 'type': 'FS'})
        else:
            task.depend_on_ids = [fields.Command.link(previous.id)]

    def _create_todos(self, new_tasks, backfill):
        """三種交辦方式；不管哪一種，都只有目前步驟變成進行中。"""
        current = self.project_id._current_step()
        if self.todo_mode == 'all':
            for line, task in backfill:
                if task.activity_plan_id != line.plan_id:
                    task.activity_plan_id = line.plan_id
            (new_tasks.filtered('todo_auto') | self.env['project.task'].union(*[task for _line, task in backfill])
             )._step_apply_todos()
        elif self.todo_mode == 'turn' and current in new_tasks and current.todo_auto:
            # 依使用者填的開始日計算到期日
            current._step_apply_todos()
        current._step_start(apply_todos=self.todo_mode != 'none')


class ProjectTemplateApplyLine(SourceAccessMixin, models.TransientModel):
    _name = 'dobtor.project.template.apply.line'
    _description = 'Apply Step Template Line'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('dobtor.project.template.apply', required=True, ondelete='cascade')
    sequence = fields.Integer()
    selected = fields.Boolean(string='Apply')
    exists = fields.Boolean(string='Already in Project')
    task_id = fields.Many2one('project.task', ondelete='set null')
    plan_id = fields.Many2one('mail.activity.plan', string='Step', required=True, ondelete='cascade')
    milestone_name = fields.Char(string='Milestone')
    basis = fields.Selection([('start', 'Project start'), ('prev', 'Previous step completed')], string='Counted From')
    offset_days = fields.Integer(string='Working Days After')
    user_id = fields.Many2one(
        'res.users', string='Assignee', domain=[('share', '=', False)],
        compute='_compute_user_id', compute_sudo=False, store=True, readonly=False)
    date_start = fields.Date(string='Start', compute='_compute_dates', compute_sudo=False, store=True, readonly=False)
    date_end = fields.Date(string='Planned Completion', compute='_compute_dates', compute_sudo=False, store=True, readonly=False)
    can_apply_todo = fields.Boolean(compute='_compute_can_apply_todo')
    apply_todo = fields.Boolean(
        string='Create To-dos', compute='_compute_apply_todo', compute_sudo=False, store=True, readonly=False)
    todo_count = fields.Integer(string='To-dos', related='plan_id.steps_count')

    @api.depends('wizard_id.user_id', 'wizard_id.assistant_id', 'plan_id', 'task_id')
    def _compute_user_id(self):
        for line in self:
            if line.task_id:
                line.user_id = line.task_id.user_ids[:1]
            else:
                line.user_id = {
                    'manager': line.wizard_id.user_id, 'assistant': line.wizard_id.assistant_id,
                }.get(line.plan_id.step_role, False)

    @api.depends('wizard_id.date_start', 'plan_id', 'basis', 'offset_days', 'task_id')
    def _compute_dates(self):
        for wizard in self.wizard_id:
            project, previous = wizard.project_id, False
            for line in wizard.line_ids.sorted('sequence'):
                if line.task_id and line.task_id._step_due():
                    # 已有的步驟用它實際的日期，後面的步驟接著算
                    start, end = project._step_dates(line.task_id, previous)
                elif wizard.date_start:
                    base = previous if line.basis == 'prev' and previous else wizard.date_start
                    start = project._workday_add(base, line.offset_days)
                    end = project._workday_add(start, max(line.plan_id.duration_days - 1, 0))
                else:
                    start = end = False
                line.date_start, line.date_end, previous = start, end, end

    @api.depends('wizard_id.todo_mode', 'task_id', 'plan_id')
    def _compute_can_apply_todo(self):
        """已有的步驟只有「一次套用」時補上，而且要還沒套過、還沒完成。"""
        for line in self:
            mode, task = line.wizard_id.todo_mode, line.task_id
            line.can_apply_todo = bool(line.plan_id.steps_count) and mode != 'none' and (
                not task or (mode == 'all' and not task.todo_applied and not task._is_step_done()))

    @api.depends('can_apply_todo')
    def _compute_apply_todo(self):
        for line in self:
            line.apply_todo = line.can_apply_todo
