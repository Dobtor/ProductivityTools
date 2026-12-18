# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class ProjectProject(models.Model):
    """專案擴展 - CRM 商機關聯

    在專案上新增 CRM 商機的反向關聯，
    提供智慧按鈕快速查看關聯商機。

    （dobtor_mail_activity_crm。）
    """
    _inherit = 'project.project'

    lead_ids = fields.One2many(
        'crm.lead', 'project_id',
        string='CRM Leads',
    )
    lead_count = fields.Integer(
        string='Lead Count',
        compute='_compute_lead_count',
    )

    @api.depends('lead_ids')
    def _compute_lead_count(self):
        if not self.env['crm.lead'].has_access('read'):
            # 沒有業務權限的人也要能開專案表單
            self.lead_count = 0
            return
        lead_data = self.env['crm.lead']._read_group(
            [('project_id', 'in', self.ids)],
            ['project_id'],
            ['__count'],
        )
        mapped_count = {project.id: count for project, count in lead_data}
        for project in self:
            project.lead_count = mapped_count.get(project.id, 0)

    def unlink(self):
        """刪除專案時，由商機帶來的關係人回到商機；只在專案登錄的一起刪除。"""
        leads = self.env['crm.lead'].sudo().with_context(active_test=False).search([('project_id', 'in', self.ids)])
        parties = self.env['project.party'].sudo().search(
            [('project_id', 'in', self.ids), ('lead_id', 'in', leads.ids)])
        if parties:
            # 沒有刪除權的人不可先動到關係人；沒有關係人時完全照原本的檢查
            self.check_access('unlink')
        for party in parties:
            same = party.lead_id.party_ids.filtered(
                lambda row: party.partner_id and row.partner_id == party.partner_id and row.role_id == party.role_id)
            if same:
                same._absorb(party)
                continue
            party.project_id = False
            party._yield_to_existing_main()
        result = super().unlink()
        # 併入同一列而沒有自己關係人的商機，補回委任人
        leads._sync_parties()
        return result

    def action_view_leads(self):
        """開啟關聯的 CRM 商機列表或表單視圖"""
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': _("%(name)s's Leads", name=self.name),
            'res_model': 'crm.lead',
            'context': {'default_project_id': self.id},
            'domain': [('project_id', '=', self.id)],
        }
        if self.lead_count == 1:
            action['view_mode'] = 'form'
            action['res_id'] = self.lead_ids.id
        else:
            action['view_mode'] = 'list,form'
        return action
