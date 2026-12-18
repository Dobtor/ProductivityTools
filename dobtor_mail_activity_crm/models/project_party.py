# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ProjectParty(models.Model):
    """關係人在商機（諮詢）與專案之間是同一筆資料，不複製。

    還沒有專案時掛在商機（lead_id）；有了專案就掛到專案（project_id），lead_id 留作來源紀錄。
    """
    _inherit = 'project.party'

    # 刪除商機時：沒有專案的列由 crm.lead.unlink 一併刪除，已在專案的列要留下
    lead_id = fields.Many2one('crm.lead', string='Source Lead', ondelete='set null', index=True)

    def _has_source(self):
        return super()._has_source() or bool(self.lead_id)

    def _get_source(self):
        return super()._get_source() or self.lead_id

    @api.depends('project_id', 'lead_id.project_type_id', 'lead_id.user_id')
    def _compute_source_values(self):
        return super()._compute_source_values()

    @api.depends('project_id', 'lead_id.name', 'lead_id.active', 'lead_id.stage_id.name')
    def _compute_source_labels(self):
        super()._compute_source_labels()
        # 有專案的列以專案為準：看不到專案就留空，不改用商機名稱頂替
        parties = self.filtered(lambda party: party.lead_id and not party.project_id)
        visible = parties.lead_id._filtered_access('read')
        for party in parties:
            lead = party.lead_id
            if lead not in visible:
                continue
            party.display_source = _("%(name)s (Inquiry)", name=lead.name or '')
            party.stage_label = lead.stage_id.name if lead.active else _("Not engaged")

    @api.constrains('role_id', 'project_id', 'partner_id', 'contact_name', 'lead_id')
    def _check_party(self):
        super()._check_party()
        # 資料庫的唯一限制不管空值，還沒有專案的列要自己檢查
        for party in self:
            if party.project_id or not party.lead_id or not party.partner_id:
                continue
            if self.sudo().search_count([
                ('id', '!=', party.id), ('project_id', '=', False), ('lead_id', '=', party.lead_id.id),
                ('partner_id', '=', party.partner_id.id), ('role_id', '=', party.role_id.id),
            ], limit=1):
                raise ValidationError(_(
                    "%(name)s already has the role %(role)s in this inquiry. "
                    "Choose another role or remove the duplicate line.",
                    name=party.partner_id.display_name, role=party.role_id.name))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_source_access('lead_id', vals_list)
        parties = super().create(vals_list)
        # 已有專案的商機，新增的列直接屬於專案
        parties.filtered(lambda party: not party.project_id).lead_id._attach_parties()
        return parties.exists()

    def write(self, vals):
        self._check_source_access('lead_id', [vals])
        return super().write(vals)

    def _other_main(self):
        # lead.party_ids 也含已掛到專案的列，那些屬於另一個來源
        source = self._get_source()
        return super()._other_main().filtered(lambda party: party._get_source() == source)

    def _absorb(self, duplicates):
        lead = duplicates.lead_id[:1]
        super()._absorb(duplicates)
        if lead and not self.lead_id:
            self.lead_id = lead

    def action_open_source(self):
        self.ensure_one()
        if self.lead_id and not self.project_id._filtered_access('read'):
            return self.lead_id._get_open_lead_action()
        return super().action_open_source()
