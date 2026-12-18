# -*- coding: utf-8 -*-

from odoo import api, fields, models


# 一次替多個任務建立時，由各任務自己決定的欄位（helpdesk_ 為服務支援的歸屬，沒安裝時沒有這些欄位）
BATCH_OWN_FIELDS = {
    'res_model', 'res_model_id', 'res_id', 'res_ids', 'res_known', 'target_ref', 'target_required',
    'project_id', 'partner_id', 'hide_project_field', 'helpdesk_scope', 'helpdesk_scope_filter',
    'helpdesk_extra', 'helpdesk_selected_label', 'helpdesk_root_model', 'helpdesk_root_res_id'}


class MailActivityCreateWizard(models.TransientModel):
    """建立待辦精靈 × 專案：選專案、由文件反推專案、專案客戶帶入。"""
    _inherit = 'mail.activity.create.wizard'

    project_id = fields.Many2one('project.project', string='Project')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if self.env.company.dobtor_activity_hide_project_fields:
            res['hide_project_field'] = True
        task_ids = self.env.context.get('schedule_task_ids')
        if task_ids:
            res.update(res_known=True, res_model='project.task', hide_project_field=True)
        return res

    @api.depends_context('active_ids', 'schedule_task_ids')
    def _compute_res_ids(self):
        super()._compute_res_ids()
        task_ids = self.env.context.get('schedule_task_ids')
        if task_ids:
            self.filtered(lambda wiz: not wiz.res_ids).res_ids = str(list(task_ids))

    @api.onchange('project_id')
    def _onchange_wizard_project(self):
        """選/改專案 → 客戶空則以專案客戶帶入（不覆蓋已選客戶）。"""
        for wiz in self:
            if wiz.project_id and not wiz.partner_id and wiz.project_id.partner_id:
                wiz.partner_id = wiz.project_id.partner_id.id

    def _wizard_fill_project_partner(self):
        """選定 res 後：專案「空時」由文件反推帶入，再由核心補客戶。

        規則：選客戶先 → 選 doc → 帶入專案；選專案先 → 選 doc → 帶入客戶。
        """
        self.ensure_one()
        if self.res_model and self.res_id and not self.project_id:
            project = self.env['mail.activity']._project_from_res(self.res_model, self.res_id)
            if project:
                self.project_id = project.id
        super()._wizard_fill_project_partner()

    def _prepare_extra_activity_values(self):
        vals = super()._prepare_extra_activity_values()
        if self.project_id:
            vals['project_id'] = self.project_id.id
        return vals

    # ------------------------------------------------------------------ 一次替多個任務建立
    def action_create_todo(self):
        """從任務清單勾選多筆：每個任務各開一個單筆視窗來建立。

        專案、客戶、跟隨者，以及其他模組依單據帶入的歸屬都跟著各自的任務，不會全部套用第一筆的；
        整批一起建立時，核心對不同專案的任務加跟隨者還會出錯。
        """
        self.ensure_one()
        task_ids = self.env.context.get('schedule_task_ids')
        if not task_ids:
            return super().action_create_todo()
        tasks = self.env['project.task'].browse(task_ids).exists()
        default_partner = self.env['res.partner'].browse(self.env.context.get('default_partner_id') or [])
        chosen_partner = self.partner_id if self.partner_id != default_partner else self.env['res.partner']
        # 使用者填的內容照搬；布林值連同「否」一起帶，其餘空白的留給各任務的預設值
        values = {
            name: value for name, value in self.copy_data()[0].items()
            if name not in BATCH_OWN_FIELDS and (value or self._fields[name].type == 'boolean')}
        context = {key: value for key, value in self.env.context.items()
                   if key != 'schedule_task_ids' and not key.startswith('default_')}
        result = {'type': 'ir.actions.act_window_close'}
        for task in tasks:
            partner = chosen_partner or task.partner_id or task.project_id.partner_id or self.partner_id
            wizard = self.with_context({
                **context, 'active_model': 'project.task', 'active_id': task.id, 'active_ids': task.ids,
            }).create({**values, 'project_id': task.project_id.id, 'partner_id': partner.id})
            result = wizard.action_create_todo()
        return result
