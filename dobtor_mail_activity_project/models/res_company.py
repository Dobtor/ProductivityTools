# -*- coding: utf-8 -*-

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    """公司擴展

    新增預設工時表專案欄位，用於：
    - 待辦完成時自動建立工時表記錄
    - 當待辦關聯文件無專案時的預設專案
    """
    _inherit = 'res.company'

    # 需求九：「啟用工時記錄」功能開關（公司層）。
    # 本橋接相依 hr_timesheet，此開關為純功能開關：
    # 關閉時隱藏活動表單 Timesheet 分頁、完成待辦不建立工時表記錄、
    # actual_hours 不加總。crm.lead.project_id 與此開關無關，恆可選。
    dobtor_activity_timesheet_enabled = fields.Boolean(
        string='Enable Activity Timesheet Recording',
        default=True,
        help='When enabled, completing an activity logs time into timesheet '
             'entries and the Timesheet tab is shown on the activity form. '
             'Disabling only hides timesheet features; CRM project selection '
             'is unaffected.',
    )

    # 待辦隱藏「專案」（與 _crm 的「商機」）欄位：專案、商機改由關聯文件／心智圖推算。
    # 預設關閉（其他實例不受影響）；dobtor_helpdesk 安裝／升級時打開。
    dobtor_activity_hide_project_fields = fields.Boolean(
        string='Hide Project / Opportunity on To-dos',
        help='Hide the Project and Opportunity fields on to-dos and the Create To-do dialog: they are '
             'derived from the linked document. Timesheets still go to the derived project, '
             'otherwise to the default timesheet project.',
    )

    # 注意：domain 不以 allow_timesheets 過濾（該欄位由 hr_timesheet 提供）；
    # 建立工時表記錄時於完成精靈驗證 project.allow_timesheets。
    default_timesheet_project_id = fields.Many2one(
        'project.project',
        string='Default Timesheet Project',
        domain="['|', ('company_id', '=', False), ('company_id', '=', id)]",
        help='When activity is completed without an associated project, this project will be used to create timesheet entries. '
             'The project must have timesheets enabled (validated by the timesheet bridge).',
    )


    # ===== 成本中心（分析計畫「部門」）=====
    # 兩個分析計畫各是一本完整的帳：薪資實際成本記「成本中心」計畫，
    # 工時分攤成本記「專案」計畫。工時若同時帶到成本中心欄，就與薪資重複計算，
    # 所以設定後所有工時一律清掉成本中心那一欄（account.analytic.line）。
    # 未設定＝不清任何欄位（行為與升級前相同）。
    activity_cost_center_plan_id = fields.Many2one(
        'account.analytic.plan',
        string='Cost Center Analytic Plan',
        domain="[('parent_id', '=', False)]",
        help='Analytic plan of the cost centers (departments). Payroll costs are '
             'recorded on it; timesheets never carry it (they are recorded on the '
             'project plan), so the same labour cost is not counted twice.',
    )
    activity_personnel_cost_account_ids = fields.Many2many(
        'account.account',
        'res_company_activity_personnel_account_rel', 'company_id', 'account_id',
        string='Personnel Cost Accounts',
        help='Expense accounts counted as personnel cost in the timesheet coverage '
             'report. Leave empty to count every expense recorded on the cost center.',
    )

    @api.constrains('activity_cost_center_plan_id')
    def _check_activity_cost_center_plan(self):
        for company in self:
            plan = company.activity_cost_center_plan_id
            if plan and plan._column_name() == 'account_id':
                raise ValidationError(_(
                    'The cost center plan cannot be the project plan: timesheets '
                    'are recorded on the project plan.'))

    def _activity_cost_center_column(self):
        """成本中心計畫在分析明細上的欄位名（x_plan<id>_id）；未設定回 False。"""
        self.ensure_one()
        plan = self.sudo().activity_cost_center_plan_id
        if not plan:
            return False
        column = plan._column_name()
        return column if column != 'account_id' else False

    # ===== 成本設定檢查 =====

    def _activity_cost_setup_issues(self):
        """回傳設定問題清單（字串）。其他模組（CRM 橋接）擴充。"""
        self.ensure_one()
        issues = []
        Line = self.env['account.analytic.line'].sudo()
        column = self._activity_cost_center_column()
        if not column:
            issues.append(_('No cost center analytic plan is set: timesheets are not '
                            'kept off the cost centers.'))
        elif column in Line._fields:
            count = Line.search_count([
                ('company_id', '=', self.id), ('project_id', '!=', False), (column, '!=', False)])
            if count:
                issues.append(_('%(count)s timesheet entries carry a cost center '
                                '(counted twice with payroll).', count=count))
        # 薪資規則帶「專案」計畫的分析帳戶 → 薪資進專案計畫，與工時重複
        # （人資薪資模組有裝才檢查，不相依）
        Rule = self.env.get('hr.salary.rule')
        if Rule is not None and 'analytic_account_id' in Rule._fields:
            project_plan, _others = self.env['account.analytic.plan']._get_all_plans()
            rules = Rule.sudo().search([('analytic_account_id', '!=', False)]).filtered(
                lambda r: r.analytic_account_id.root_plan_id == project_plan)
            if rules:
                issues.append(_('Salary rules with a project-plan analytic account '
                                '(counted twice with timesheets): %(rules)s',
                                rules=', '.join(rules.mapped('name'))))
        # 有記工時、但沒設時薪成本的員工 → 工時成本是 0
        employees = Line.search([
            ('company_id', '=', self.id), ('project_id', '!=', False),
            ('employee_id', '!=', False),
            ('date', '>=', fields.Date.subtract(fields.Date.context_today(self), days=90)),
        ]).employee_id.filtered(lambda e: not e.sudo().hourly_cost)
        if employees:
            issues.append(_('Employees logging time without an hourly cost (their '
                            'timesheets cost 0): %(names)s',
                            names=', '.join(employees.sudo().mapped('name'))))
        return issues

    def action_check_activity_cost_setup(self):
        self.ensure_one()
        issues = self._activity_cost_setup_issues()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Cost Setup Check'),
                'message': Markup('<br/>').join(Markup('• ') + escape(i) for i in issues)
                           if issues else _('No problem found.'),
                'type': 'warning' if issues else 'success',
                'sticky': bool(issues),
            },
        }


class ResConfigSettings(models.TransientModel):
    """系統設定擴展

    在系統設定中顯示預設工時表專案設定。
    """
    _inherit = 'res.config.settings'

    dobtor_activity_timesheet_enabled = fields.Boolean(
        related='company_id.dobtor_activity_timesheet_enabled',
        string='Enable Activity Timesheet Recording',
        readonly=False,
    )
    # 啟用週報管理（feature flag，以群組隱含切換週報選單/視圖顯示）
    timesheet_project_id = fields.Many2one(
        related='company_id.default_timesheet_project_id',
        string='Default Timesheet Project',
        readonly=False,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
    )
    dobtor_activity_hide_project_fields = fields.Boolean(
        related='company_id.dobtor_activity_hide_project_fields', readonly=False)
    activity_cost_center_plan_id = fields.Many2one(
        related='company_id.activity_cost_center_plan_id', readonly=False)
    activity_personnel_cost_account_ids = fields.Many2many(
        related='company_id.activity_personnel_cost_account_ids', readonly=False)

    def action_check_activity_cost_setup(self):
        return self.company_id.action_check_activity_cost_setup()
