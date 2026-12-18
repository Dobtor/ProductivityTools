# -*- coding: utf-8 -*-
"""交辦：從專案、任務或已連結專案的對話建立待辦，直接掛到選定的任務或專案。"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

# 交辦時只採用這些預設值：對話可能另外帶入其他模組的歸屬設定，會讓待辦掛到別的單據
DELEGATION_DEFAULTS = {
    'default_' + name for name in (
        'project_id', 'task_id', 'partner_id', 'summary', 'note', 'source_message_id',
        'activity_type_id', 'activity_user_id', 'date_deadline', 'urgency', 'importance', 'estimated_hours')
}


class MailActivityCreateWizard(models.TransientModel):
    _inherit = 'mail.activity.create.wizard'

    # 有值＝交辦模式：待辦掛在選定的任務，沒選任務就掛在專案
    delegation_mode = fields.Selection([
        ('limited', 'Listed Projects'),  # 只能選 project_candidate_ids，必選
        ('open', 'Any Project'),         # 專案可不選；沒選就照原本的目標
    ])
    project_candidate_ids = fields.Many2many(
        'project.project', 'mail_activity_create_wizard_project_rel', 'wizard_id', 'project_id',
        string='Available Projects')
    task_id = fields.Many2one('project.task', string='Task')

    # ------------------------------------------------------------------ 開啟
    @api.model
    def _delegation_action(self, projects=None, context=None):
        """開啟交辦視窗；projects 空白＝不限專案。改用自己的視圖或標題的模組覆寫這裡。"""
        view = self.env.ref('dobtor_mail_activity_project.mail_activity_create_wizard_view_form_delegate')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Delegate'),
            'res_model': self._name,
            'view_mode': 'form',
            'views': [(view.id, 'form')],
            'target': 'new',
            'context': {
                **(context or {}),
                **({'project_candidate_ids': projects.ids} if projects else {'delegation_open': True}),
            },
        }

    @api.model
    def _delegation_env(self):
        """交辦模式的環境：去掉從按鈕或對話帶來、會指定其他目標的 context。"""
        limited = bool(self.env.context.get('project_candidate_ids'))
        context = {
            key: value for key, value in self.env.context.items()
            if not (limited and key.startswith('active_')) and (
                not key.startswith('default_') or key in DELEGATION_DEFAULTS)
        }
        return self.env(context=context)

    @api.model
    def _is_delegation_context(self):
        return bool(self.env.context.get('project_candidate_ids') or self.env.context.get('delegation_open'))

    @api.model
    def default_get(self, fields_list):
        if not self._is_delegation_context():
            return super().default_get(fields_list)
        ids = self.env.context.get('project_candidate_ids') or []
        candidates = self.env['project.project'].browse(ids).exists()._filtered_access('read')
        res = super(MailActivityCreateWizard, self.with_env(self._delegation_env())).default_get(fields_list)
        if ids:
            project = candidates.filtered(lambda p: p.id == res.get('project_id')) or candidates[:1]
        else:
            project = self.env['project.project'].browse(
                res.get('project_id') or self._active_document_project().id).exists()._filtered_access('read')
        task = self.env['project.task'].browse(res.get('task_id')).exists()
        if task.project_id != project:
            task = project._current_step() if project else task.browse()
        values = {
            'delegation_mode': 'limited' if ids else 'open',
            'project_candidate_ids': [fields.Command.set(candidates.ids)],
            'project_id': project.id,
            'task_id': task._filtered_access('read').id,
            'partner_id': project.partner_id.id or res.get('partner_id'),
            'activity_user_id': self.env.context.get('default_activity_user_id')
            or self._delegation_user(project, task).id,
        }
        res.update({name: value for name, value in values.items() if name in fields_list})
        return res

    @api.model
    def _active_document_project(self):
        """開啟視窗的單據（任務或專案）所屬的專案。視窗要先帶出來，使用者清空才有意義。"""
        model, res_id = self.env.context.get('active_model'), self.env.context.get('active_id')
        if model not in ('project.task', 'project.project') or not res_id:
            return self.env['project.project']
        return self.env['mail.activity'].sudo()._project_from_res(model, res_id)

    @api.model
    def _delegation_user(self, project, task):
        """交給誰：目前的執行人、任務負責人、專案負責人、自己。"""
        activity = project.next_activity_id.sudo()
        current = activity.user_id if activity and (
            not task or (activity.res_model == 'project.task' and activity.res_id == task.id)) else activity.user_id.browse()
        return (current or task.user_ids[:1] or project.user_id or self.env.user).with_env(self.env)

    @api.onchange('project_id')
    def _onchange_wizard_project(self):
        super()._onchange_wizard_project()
        for wizard in self.filtered('delegation_mode'):
            project = wizard.project_id
            if project and wizard.task_id.project_id == project:
                continue  # 開啟視窗時帶入的任務，不要換成目前的任務
            wizard.partner_id = project.partner_id or wizard.partner_id
            wizard.task_id = project._origin._current_step()._filtered_access('read') if project else False
            wizard.activity_user_id = self._delegation_user(project._origin, wizard.task_id._origin)

    @api.onchange('task_id')
    def _onchange_wizard_task(self):
        for wizard in self.filtered('delegation_mode'):
            wizard.activity_user_id = self._delegation_user(wizard.project_id._origin, wizard.task_id._origin)

    # ------------------------------------------------------------------ 建立
    @api.model_create_multi
    def create(self, vals_list):
        if self._is_delegation_context():
            self = self.with_env(self._delegation_env())
        return super().create(vals_list)

    def _get_applied_on_records(self):
        """目標由選定的任務與專案決定，不看 res_model／res_ids：
        那兩個欄位來自開啟視窗的單據，使用者換專案後會掛到別的專案。"""
        self.ensure_one()
        if not self.delegation_mode:
            return super()._get_applied_on_records()
        if self.task_id:
            return self.task_id
        project = self.project_id
        if not project and self.delegation_mode == 'open':
            records = super()._get_applied_on_records()
            opened_with = self._active_document_project().with_env(self.env)
            if records._name in ('project.task', 'project.project') and opened_with._filtered_access('read'):
                # 視窗原本帶著專案，是使用者清空的：建立不掛單據的待辦。看不到專案的人沒得清，照原本的
                return self.env['mail.activity'].browse()
            return records
        # 一般專案使用者不能在專案上排活動；改成不掛單據、只記專案，下一步一樣算得到
        return project if project.has_access('write') else self.env['mail.activity'].browse()

    def _delegation_drop_origin(self):
        """改選或清空專案後，拿掉開窗單據帶來的歸屬。

        裝了服務支援時，歸屬會優先決定待辦掛在哪裡、屬於哪個專案，而交辦視窗看不到那些欄位。
        """
        origin = (self.env.context.get('active_model'), self.env.context.get('active_id'))
        target = self.task_id or self.project_id
        cleared = not target and origin[0] in ('project.task', 'project.project')
        if cleared or (target and (target._name, target.id) != origin):
            self.write({name: False for name in (
                'helpdesk_scope', 'helpdesk_scope_filter', 'helpdesk_extra') if name in self._fields})

    def action_create_todo(self):
        self.ensure_one()
        if not self.delegation_mode:
            return super().action_create_todo()
        listed = self.delegation_mode == 'open' or (
            self.project_id and self.project_id in self.project_candidate_ids)
        if not listed or (self.task_id and self.task_id.project_id != self.project_id):
            # 畫面的選單已經限制過，這裡是最後一道檢查
            raise UserError(_("The selection does not match. Close this window and open it again."))
        self._delegation_drop_origin()
        context = {  # 開窗時的預設專案不可再套用到新待辦，否則清空或改選後又被填回來
            key: value for key, value in self._delegation_env().context.items()
            if key not in ('default_project_id', 'default_task_id')}
        return super(MailActivityCreateWizard, self.with_context(context)).action_create_todo()


class ProjectProject(models.Model):
    _inherit = 'project.project'

    def action_delegate_activity(self):
        self.ensure_one()
        return self.env['mail.activity.create.wizard']._delegation_action(self, {'default_project_id': self.id})


class ProjectTask(models.Model):
    _inherit = 'project.task'

    def action_delegate_activity(self):
        self.ensure_one()
        if not self.project_id:
            return self.action_create_related_activity()
        return self.env['mail.activity.create.wizard']._delegation_action(
            self.project_id, {'default_project_id': self.project_id.id, 'default_task_id': self.id})


class MailMessage(models.Model):
    _inherit = 'mail.message'

    def action_create_activity_from_message(self):
        """對話有連結專案時改開交辦視窗；沒有連結就完全照原本的。"""
        action = super().action_create_activity_from_message()
        if self.model != 'discuss.channel' or not self.res_id:
            return action
        channel = self.env['discuss.channel'].browse(self.res_id)
        projects = channel._linked_projects_for_todo()
        if not projects:
            return action
        return self.env['mail.activity.create.wizard']._delegation_action(projects, action.get('context'))
