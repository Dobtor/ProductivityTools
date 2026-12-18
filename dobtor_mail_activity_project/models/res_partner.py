# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ResPartner(models.Model):
    _inherit = 'res.partner'

    party_ids = fields.One2many('project.party', 'partner_id', string='Related Projects')
    party_count = fields.Integer(string='Related Project Count', compute='_compute_party_count')

    def _party_domain(self):
        """公司聯絡人同時列出其下聯絡人參與的專案。"""
        self.ensure_one()
        return [('partner_id', 'child_of', self.id)]

    @api.depends('party_ids')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_party_count(self):
        # 不用 sudo：數量也不可透露看不到的專案
        Party = self.env['project.party']
        for partner in self:
            partner.party_count = Party.search_count(partner._party_domain()) if partner.id else 0

    def action_view_related_projects(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'dobtor_mail_activity_project.project_party_action')
        title = _("%(name)s's Related Projects", name=self.display_name)
        action.update({
            'name': title,
            'display_name': title,  # 麵包屑優先用 display_name
            'domain': self._party_domain(),
            'context': {'search_default_group_by_stage': 1},
        })
        return action

    @api.ondelete(at_uninstall=False)
    def _unlink_except_project_party(self):
        # sudo 只用來找出有沒有被使用；名稱以使用者的權限取，看不到的只說有、不說是哪個
        all_parties = self.env['project.party'].sudo().search([('partner_id', 'in', self.ids)])
        if not all_parties:
            return
        visible = all_parties.sudo(False)._filtered_access('read')
        names = list(dict.fromkeys(filter(None, visible.mapped('display_source'))))
        lines = ['- %s' % name for name in names[:10]]
        if len(names) > 10 or len(visible.filtered('display_source')) < len(all_parties):
            lines.append('- ' + _("Other projects not listed here"))
        raise UserError(_(
            "%(contacts)s cannot be deleted because it is a related party of:\n%(projects)s\n"
            "Remove it from these projects first, or archive the contact instead.",
            contacts=', '.join(all_parties.partner_id.mapped('display_name')),
            projects='\n'.join(lines)))


class MergePartnerAutomatic(models.TransientModel):
    _inherit = 'base.partner.merge.automatic.wizard'

    @api.model
    def _update_foreign_keys(self, src_partners, dst_partner):
        """原生遇到唯一限制衝突時，會把來源聯絡人的關係人「全部」刪掉，所以先併掉重複的。"""
        parties = self.env['project.party'].sudo().search(
            [('partner_id', 'in', (src_partners | dst_partner).ids)])
        groups = parties.grouped(lambda party: (party._get_source()._name, party._get_source().id, party.role_id))
        for rows in groups.values():
            if len(rows) > 1:
                keep = rows.filtered(lambda party: party.partner_id == dst_partner)[:1] or rows[:1]
                keep._absorb(rows - keep)
        self.env.flush_all()
        return super()._update_foreign_keys(src_partners, dst_partner)
