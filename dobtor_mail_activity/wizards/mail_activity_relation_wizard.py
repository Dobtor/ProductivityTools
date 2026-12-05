# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class MailActivityRelationWizard(models.TransientModel):
    """「關聯」：顯示這筆待辦掛在哪張單據、哪個客戶，可開啟單據；
    其他模組在這裡加修改關聯的入口（例：服務支援的「改歸屬」）。"""
    _name = 'mail.activity.relation.wizard'
    _inherit = 'mail.activity.action.wizard.mixin'
    _description = 'Activity Relation'

    partner_id = fields.Many2one(related='activity_id.partner_id', string='Customer')
    has_document = fields.Boolean(compute='_compute_has_document')

    @api.depends('activity_id')
    def _compute_has_document(self):
        for wiz in self:
            act = wiz.activity_id
            wiz.has_document = bool(act and act.res_model and act.res_id)

    def action_open_document(self):
        """以彈窗開啟掛載的單據。"""
        self.ensure_one()
        return self.activity_id.action_open_document()
