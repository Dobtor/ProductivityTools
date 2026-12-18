# -*- coding: utf-8 -*-
from odoo import _, api, models


class MailActivity(models.Model):
    """地政畫面（context land_ui）的待辦用語；其他畫面不變。"""
    _inherit = 'mail.activity'

    @api.depends_context('land_ui')
    def _compute_res_document_display(self):
        """相關文件顯示為「步驟／名稱」「案件／名稱」。"""
        super()._compute_res_document_display()
        if not self.env.context.get('land_ui'):
            return
        labels = {
            'project.task': _('Step'),
            'project.project': _('Case'),
            'crm.lead': _('Consultation'),
        }
        for activity in self.filtered('res_document_display'):
            if activity.res_model in labels:
                _model, separator, name = activity.res_document_display.partition(' / ')
                if separator:
                    activity.res_document_display = '%s / %s' % (labels[activity.res_model], name)

    def _land_action(self, action):
        """讓接著開的精靈也用地政用語。"""
        if self.env.context.get('land_ui'):
            action['context'] = {**(action.get('context') or {}), 'land_ui': True}
            if action['res_model'] == 'mail.activity.done.wizard':
                view = self.env.ref('dobtor_land_administration_agent.land_done_wizard_view_form')
                action['views'] = [(view.id, 'form')]
        return action

    def action_done_wizard(self):
        return self._land_action(super().action_done_wizard())

    def action_postpone_wizard(self):
        return self._land_action(super().action_postpone_wizard())

    def action_reassign_activity(self):
        return self._land_action(super().action_reassign_activity())

    def action_cancel(self):
        return self._land_action(super().action_cancel())

    def _continue_todo_action(self):
        """完成並安排下一件：改開交辦視窗，帶入同一個案件。"""
        action = super()._continue_todo_action()
        if not self.env.context.get('land_ui'):
            return action
        case = self._progress_projects()[:1].with_env(self.env)._filtered_access('read')
        return self.env['mail.activity.create.wizard']._delegation_action(
            context={**action['context'], 'default_project_id': case.id})

    @api.model
    def action_land_new_todo(self):
        """每週待辦的「新增」：案件可不選（事務所的一般待辦）。"""
        return self.env['mail.activity.create.wizard'].with_context(land_ui=True)._delegation_action()

    def action_open_case(self):
        """待辦表單上的「開啟案件」；掛在諮詢上的開啟諮詢。"""
        self.ensure_one()
        if self.res_model == 'crm.lead':
            return self.env['crm.lead'].browse(self.res_id)._get_open_lead_action()
        case = self._progress_projects()[:1].with_env(self.env)
        return case._get_open_project_action() if case else False


class DiscussChannel(models.Model):
    _inherit = 'discuss.channel'

    @api.model
    def _project_line_text(self, projects):
        """連結的都是有案由的案件時，對話說明寫「連結案件」。"""
        if all(project.project_type_id for project in projects):
            return _("Linked cases: %(cases)s", cases=", ".join(projects.mapped('display_name')))
        return super()._project_line_text(projects)


class MailActivityActionWizardMixin(models.AbstractModel):
    _inherit = 'mail.activity.action.wizard.mixin'

    @api.depends_context('land_ui')
    def _compute_res_display(self):
        super()._compute_res_display()
        if self.env.context.get('land_ui'):
            for wizard in self:
                wizard.res_display = wizard.activity_id.res_document_display


class MailActivityCreateWizard(models.TransientModel):
    _inherit = 'mail.activity.create.wizard'

    @api.model
    def _is_land_delegation(self, projects):
        """由地政畫面開啟，或承辦同仁交辦的都是有案由的案件。

        LINE 對話不在地政選單裡，沒有 land_ui，所以看使用者與對話連結的案件來判斷；
        只要混有一般專案，或不是承辦同仁，就用一般用語。
        """
        if self.env.context.get('land_ui'):
            return True
        return bool(
            projects and all(project.project_type_id for project in projects)
            and self.env.user.has_group('dobtor_land_administration_agent.group_land_user'))

    @api.model
    def _delegation_action(self, projects=None, context=None):
        action = super()._delegation_action(projects, context)
        if self._is_land_delegation(projects):
            view = self.env.ref('dobtor_land_administration_agent.land_delegate_view_form')
            action.update(
                name=_('Delegate Work') if projects else _('New To-do'),
                views=[(view.id, 'form')],
                context={**action['context'], 'land_ui': True})
        return action
