# -*- coding: utf-8 -*-
from odoo import _, api, models

MODULE = 'dobtor_land_administration_agent.'
# 開啟待辦時改用的視圖：{原本的視圖: 地政視圖}。沒有指定視圖的表單也用地政表單
TODO_VIEWS = {
    'form': (('mail_activity_view_form_schedule', 'mail_activity_view_form_unassigned'), 'land_todo_view_form'),
    'kanban': (('mail_activity_view_kanban_schedule', 'mail_activity_view_kanban_compact'), 'land_todo_view_kanban'),
}


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        """從選單、智慧按鈕、聊天區或彈窗開待辦，都是同一張地政表單與卡片。"""
        native, land = TODO_VIEWS.get(view_type, ((), None))
        if land and not self.env.context.get('%s_view_ref' % view_type):
            res_id = self.env['ir.model.data']._xmlid_to_res_id
            if (not view_id and view_type == 'form') or (
                    view_id in [res_id('dobtor_mail_activity.%s' % name) for name in native]):
                view_id = res_id(MODULE + land) or view_id
        return super()._get_view(view_id, view_type, **options)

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
