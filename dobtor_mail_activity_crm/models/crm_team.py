# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class CrmTeam(models.Model):
    """業務團隊 × 售前成本／成本中心

    - presales_project_id：團隊的「售前」專案。商機還沒有自己的專案前，商機待辦
      的工時記在這裡（多個客戶共用，以工時上的「商機」欄位區分）。沒設的團隊沿用
      公司預設工時專案。
    - cost_center_account_id：團隊所屬的成本中心（成本中心分析計畫的帳戶）。
      銷售訂單明細依團隊帶入，營收記到部門；從商機建立的專案也標上它。
    """
    _inherit = 'crm.team'

    presales_project_id = fields.Many2one(
        'project.project', string='Presales Project',
        domain="[('allow_timesheets', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        help="Shared project where time spent on this team's opportunities is logged "
             "until an opportunity gets its own project. Moving an opportunity to its "
             "own project moves its timesheets along.")
    cost_center_account_id = fields.Many2one(
        'account.analytic.account', string='Cost Center',
        help='Cost center (analytic account of the cost center plan) of this team. '
             'Sales order lines of the team are recorded on it.')

    @api.constrains('cost_center_account_id')
    def _check_cost_center_account(self):
        for team in self:
            account = team.cost_center_account_id
            if not account:
                continue
            company = team.company_id or self.env.company
            plan = company.activity_cost_center_plan_id
            if not plan or account.root_plan_id != plan:
                raise ValidationError(_(
                    'The cost center of team "%(team)s" must be an analytic account of '
                    'the cost center plan set in the settings.', team=team.display_name))
