# -*- coding: utf-8 -*-
from odoo import api, fields, models


class NoteNote(models.Model):
    """會議記錄 × 商機

    lead_id：會議記錄所屬商機。預設＝第一個「有進行中商機」的客戶公司、最近更新
    的那個進行中商機（未封存、不在成交階段）。可在會議記錄上改。
    會議記錄的專案改以商機的專案優先（洽談中是業務團隊的共用售前專案，
    成交後是交付專案）；商機沒有專案時沿用客戶的專案。
    """
    _inherit = 'note.note'

    lead_id = fields.Many2one(
        'crm.lead', string='Opportunity',
        compute='_compute_lead_id', store=True, readonly=False,
        index='btree_not_null', ondelete='set null',
        domain="[('type', '=', 'opportunity')]",
        help='Opportunity this meeting belongs to. Time logged on to-dos created from '
             'the meeting minutes counts as presales cost of the opportunity.')

    @api.depends('note_type', 'customer_partner_ids')
    def _compute_lead_id(self):
        for note in self:
            note.lead_id = note._meeting_default_lead()

    def _meeting_default_lead(self):
        self.ensure_one()
        Lead = self.env['crm.lead']
        if self.note_type != 'meeting':
            return Lead
        company = (self.company_id or self.env.company)._origin
        # onchange 時 customer_partner_ids 是 NewId，搜尋條件要用實際 id
        for customer in self.customer_partner_ids._origin:
            lead = Lead.search([
                ('type', '=', 'opportunity'),
                ('partner_id', 'child_of', customer.commercial_partner_id.id),
                ('company_id', 'in', [False, company.id]),
                ('stage_id.is_won', '=', False),
            ], order='write_date desc, id desc', limit=1)
            if lead:
                return lead
        return Lead

    @api.depends('lead_id', 'lead_id.project_id')
    def _compute_project_id(self):
        super()._compute_project_id()

    def _meeting_default_project(self):
        if self.note_type == 'meeting' and self.lead_id.project_id:
            return self.lead_id.project_id
        return super()._meeting_default_project()
