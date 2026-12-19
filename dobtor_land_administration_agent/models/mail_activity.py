# -*- coding: utf-8 -*-
from odoo import _, api, models

MODULE = 'dobtor_land_administration_agent.'


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def _compute_res_document_display(self):
        """「任務 / 名稱」的前半段是模型名稱，換成地政用語；名稱是使用者的資料，不動。"""
        super()._compute_res_document_display()
        terms = self.env['land.terms']
        for activity in self.filtered('res_document_display'):
            label, separator, name = activity.res_document_display.partition(' / ')
            if separator:
                activity.res_document_display = terms._replace(label) + separator + name

    def _continue_todo_action(self):
        """完成並安排下一件：開交辦視窗，帶入同一個案件；掛在諮詢上的仍掛在諮詢。"""
        action = super()._continue_todo_action()
        case = self._progress_projects()[:1].with_env(self.env)._filtered_access('read')
        return self.env['mail.activity.create.wizard']._delegation_action(
            context={**action['context'], 'default_project_id': case.id})

    @api.model
    def action_land_new_todo(self):
        """每週待辦的「新增」：案件可不選（事務所的一般待辦）。"""
        return self.env['mail.activity.create.wizard']._delegation_action()

    def action_open_case(self):
        """待辦表單上的「開啟案件」；掛在諮詢上的開啟諮詢。"""
        self.ensure_one()
        if self.res_model == 'crm.lead':
            return self.env['crm.lead'].browse(self.res_id)._get_open_lead_action()
        case = self._progress_projects()[:1].with_env(self.env)
        return case._get_open_project_action() if case else False


class MailActivityActionWizardMixin(models.AbstractModel):
    _inherit = 'mail.activity.action.wizard.mixin'

    def _compute_res_display(self):
        """完成、延期、改派等視窗的「相關文件」，與待辦表單寫法一致。"""
        super()._compute_res_display()
        for wizard in self:
            wizard.res_display = wizard.activity_id.res_document_display


class MailActivityCreateWizard(models.TransientModel):
    _inherit = 'mail.activity.create.wizard'

    @api.model
    def _delegation_action(self, projects=None, context=None):
        """從案件、步驟、LINE 對話或每週待辦開的交辦視窗。"""
        action = super()._delegation_action(projects, context)
        action.update(
            name=_('Delegate Work') if projects else _('New To-do'),
            views=[(self.env.ref(MODULE + 'land_delegate_view_form').id, 'form')])
        return action
