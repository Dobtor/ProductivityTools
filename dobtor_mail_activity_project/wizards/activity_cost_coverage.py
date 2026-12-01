# -*- coding: utf-8 -*-
"""工時覆蓋率：各成本中心「工時已分攤成本 ÷ 實際人力成本」。

- 實際人力成本：記在成本中心（分析計畫）、不是工時的費用明細（薪資傳票等）。
  公司設了「人力成本科目」時只算那些科目。
- 工時已分攤成本：期間工時的成本，依記工時員工的部門對應到成本中心
  （人資薪資模組的部門分析帳戶；部門沒設就沿用上級部門的）。
- 差額＝沒記工時或閒置的人力；也用來檢查時薪成本設得準不準。
兩者分屬不同分析計畫，這裡只並列比較、不相加。
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ActivityCostCoverageWizard(models.TransientModel):
    _name = 'activity.cost.coverage.wizard'
    _description = 'Timesheet Coverage Report'

    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company)
    date_from = fields.Date(
        string='From', required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(
        string='To', required=True,
        default=lambda self: fields.Date.end_of(fields.Date.context_today(self), 'month'))
    line_ids = fields.One2many(
        'activity.cost.coverage.line', 'wizard_id', string='Lines')

    @api.model
    def _department_cost_center(self, department):
        """部門 → 成本中心分析帳戶（人資薪資模組有部門鏈就用它）"""
        if not department:
            return self.env['account.analytic.account']
        if hasattr(department, '_payroll_analytic_account'):
            return department._payroll_analytic_account()
        if 'analytic_account_id' in department._fields:
            return department.sudo().analytic_account_id
        return self.env['account.analytic.account']

    def _compute_rows(self):
        """回傳 {成本中心帳戶 id: [實際成本, 已分攤成本]}（成本為正數）"""
        self.ensure_one()
        company = self.company_id
        column = company._activity_cost_center_column()
        Line = self.env['account.analytic.line'].sudo()
        if not column or column not in Line._fields:
            raise UserError(_('Set the cost center analytic plan in the settings first.'))
        base = [('company_id', '=', company.id),
                ('date', '>=', self.date_from), ('date', '<=', self.date_to)]
        rows = {}

        actual_domain = base + [(column, '!=', False), ('project_id', '=', False),
                                ('amount', '<', 0)]
        if company.activity_personnel_cost_account_ids:
            actual_domain.append(
                ('general_account_id', 'in', company.activity_personnel_cost_account_ids.ids))
        for account, amount in Line._read_group(actual_domain, [column], ['amount:sum']):
            rows.setdefault(account.id, [0.0, 0.0])[0] += -amount

        plan = company.activity_cost_center_plan_id
        for employee, amount in Line._read_group(
                base + [('project_id', '!=', False), ('employee_id', '!=', False)],
                ['employee_id'], ['amount:sum']):
            account = self._department_cost_center(employee.sudo().department_id)
            if not account or account.root_plan_id != plan:
                account_id = False  # 對不到成本中心
            else:
                account_id = account.id
            rows.setdefault(account_id, [0.0, 0.0])[1] += -amount
        return rows

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.env['activity.cost.coverage.line'].create([
            {'wizard_id': self.id, 'cost_center_id': account_id,
             'actual_cost': actual, 'allocated_cost': allocated}
            for account_id, (actual, allocated) in self._compute_rows().items()
        ])
        return {
            'type': 'ir.actions.act_window',
            'name': _('Timesheet Coverage %(from)s – %(to)s',
                      **{'from': self.date_from, 'to': self.date_to}),
            'res_model': 'activity.cost.coverage.line',
            'view_mode': 'list',
            'domain': [('wizard_id', '=', self.id)],
            'target': 'current',
        }


class ActivityCostCoverageLine(models.TransientModel):
    _name = 'activity.cost.coverage.line'
    _description = 'Timesheet Coverage Line'
    _order = 'actual_cost desc'

    wizard_id = fields.Many2one(
        'activity.cost.coverage.wizard', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='wizard_id.company_id.currency_id')
    cost_center_id = fields.Many2one(
        'account.analytic.account', string='Cost Center',
        help='Empty: timesheets of employees whose department has no cost center.')
    actual_cost = fields.Monetary(string='Actual Personnel Cost')
    allocated_cost = fields.Monetary(string='Allocated by Timesheets')
    unallocated_cost = fields.Monetary(
        string='Not Covered', compute='_compute_coverage',
        help='Actual cost minus timesheet cost: time not logged, idle time, or '
             'hourly costs set too low.')
    coverage_rate = fields.Float(string='Coverage (%)', compute='_compute_coverage')

    @api.depends('actual_cost', 'allocated_cost')
    def _compute_coverage(self):
        for line in self:
            line.unallocated_cost = line.actual_cost - line.allocated_cost
            line.coverage_rate = (
                line.allocated_cost / line.actual_cost * 100 if line.actual_cost else 0.0)
