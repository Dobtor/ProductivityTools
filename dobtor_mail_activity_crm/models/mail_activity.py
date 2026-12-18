# -*- coding: utf-8 -*-

from odoo import _, api, fields, models


class MailActivity(models.Model):
    """待辦 × 商機

    lead_id：這張待辦屬於哪個商機。關聯文件是商機時自動帶入；關聯文件不是商機
    （例如會議記錄）但屬於某商機時可明寫（dobtor_meeting_minutes_crm 由會議記錄帶入）。
    完成時登錄的工時依它歸到商機（account.analytic.line.lead_id）→ 售前成本、
    成交時搬到交付專案。
    """
    _inherit = 'mail.activity'

    lead_id = fields.Many2one(
        'crm.lead', string='Opportunity',
        compute='_compute_lead_id', store=True, readonly=False,
        index='btree_not_null', ondelete='set null',
        help='Opportunity this activity belongs to. Time logged on it counts as '
             'presales cost of the opportunity.')

    @api.depends('res_model', 'res_id')
    def _compute_lead_id(self):
        """關聯文件是商機 → 帶入；否則保留原值（可能是明寫的）。"""
        lead_ids = {a.res_id for a in self if a.res_model == 'crm.lead' and a.res_id}
        existing = set(self.env['crm.lead'].sudo().with_context(active_test=False)
                       .browse(lead_ids).exists().ids)
        for activity in self:
            if activity.res_model == 'crm.lead' and activity.res_id in existing:
                activity.lead_id = activity.res_id
            elif not activity.lead_id:
                activity.lead_id = False

    @api.depends('lead_id.name')
    def _compute_source_labels(self):
        """掛在商機上的待辦顯示商機名稱；看不到商機就留空。"""
        super()._compute_source_labels()
        on_lead = self.filtered(lambda a: a.res_model == 'crm.lead' and a.res_id)
        leads = self.env['crm.lead'].browse(on_lead.mapped('res_id')).exists()._filtered_access('read')
        names = {lead.id: lead.name for lead in leads}
        for activity in on_lead:
            name = names.get(activity.res_id)
            activity.project_label = _("%(name)s (Inquiry)", name=name) if name else False

    def _guarded_related_fields(self):
        return super()._guarded_related_fields() | {'lead_id'}

    def _get_timesheet_project(self):
        """所屬商機有專案 → 以商機專案登錄工時（優先於待辦專案／公司預設）。
        商機專案是共用的售前專案時，工時記在售前專案，並依 lead_id 歸到商機。"""
        self.ensure_one()
        lead = self.lead_id
        if not lead and self.res_model == 'crm.lead' and self.res_id:
            lead = self.env['crm.lead'].browse(self.res_id).exists()
        if lead.project_id:
            return lead.project_id
        return super()._get_timesheet_project()

    def _fallback_partner_id(self):
        """res 推不出客戶時，以所屬商機的客戶帶入（優先於專案客戶：售前專案沒有客戶）。"""
        return self.lead_id.partner_id.id or super()._fallback_partner_id()
