# -*- coding: utf-8 -*-
from odoo import _, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _activity_cost_setup_issues(self):
        """成本設定檢查（CRM）：有商機的業務團隊沒設售前專案／成本中心。"""
        issues = super()._activity_cost_setup_issues()
        teams = self.env['crm.lead'].sudo().search([
            ('type', '=', 'opportunity'), ('company_id', 'in', [False, self.id]),
        ]).team_id
        no_presales = teams.filtered(lambda t: not t.presales_project_id)
        if no_presales:
            issues.append(_(
                'Sales teams without a presales project (their opportunities use the '
                'default timesheet project): %(teams)s',
                teams=', '.join(no_presales.mapped('name'))))
        if self._activity_cost_center_column():
            no_center = teams.filtered(lambda t: not t.cost_center_account_id)
            if no_center:
                issues.append(_(
                    'Sales teams without a cost center (their sales are not recorded on '
                    'a cost center): %(teams)s',
                    teams=', '.join(no_center.mapped('name'))))
        return issues
