# -*- coding: utf-8 -*-
from odoo import api, fields, models


class AccountAnalyticLine(models.Model):
    """工時 × 商機：售前成本歸屬。

    lead_id 由來源待辦帶出（存起來），報表才能依商機、業務團隊、成交／失敗、
    失敗原因分組；成交時依它把工時從售前專案搬到交付專案。
    直接在工時表記工時時也可手動選商機。
    """
    _inherit = 'account.analytic.line'

    lead_id = fields.Many2one(
        'crm.lead', string='Opportunity',
        compute='_compute_lead_id', store=True, readonly=False,
        index='btree_not_null', ondelete='set null')
    lead_team_id = fields.Many2one(
        related='lead_id.team_id', string='Sales Team', store=True)
    lead_lost_reason_id = fields.Many2one(
        related='lead_id.lost_reason_id', string='Lost Reason', store=True)
    lead_state = fields.Selection([
        ('open', 'In Progress'),
        ('won', 'Won'),
        ('lost', 'Lost'),
    ], string='Opportunity Status', compute='_compute_lead_state', store=True)

    @api.depends('activity_id.lead_id')
    def _compute_lead_id(self):
        for line in self:
            if line.activity_id.lead_id:
                line.lead_id = line.activity_id.lead_id
            elif not line.lead_id:
                line.lead_id = False

    @api.depends('lead_id.active', 'lead_id.probability', 'lead_id.stage_id.is_won')
    def _compute_lead_state(self):
        for line in self:
            lead = line.lead_id
            if not lead:
                line.lead_state = False
            elif lead.stage_id.is_won:
                line.lead_state = 'won'
            elif not lead.active and not lead.probability:
                line.lead_state = 'lost'
            else:
                line.lead_state = 'open'
