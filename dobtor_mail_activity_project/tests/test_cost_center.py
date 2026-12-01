# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCostCenter(TransactionCase):
    """成本中心：工時只記專案計畫，薪資只記成本中心計畫 → 同一份人力成本不重複。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.plan = cls.env['account.analytic.plan'].create({'name': '部門（測試）'})
        cls.column = cls.plan._column_name()
        cls.sales_dept = cls.env['account.analytic.account'].create({
            'name': '業務一部', 'plan_id': cls.plan.id})
        cls.project = cls.env['project.project'].create({
            'name': '售前', 'allow_timesheets': True})
        # 專案上也標了部門 → Odoo 預設會把它抄到工時
        cls.project[cls.column] = cls.sales_dept
        cls.employee = cls.env['hr.employee'].create({
            'name': '業務員', 'hourly_cost': 375.0})

    # 固定在過去的日期，不和示範資料的工時混在一起
    DAY = '2001-01-15'

    def _timesheet(self, hours=160.0):
        return self.env['account.analytic.line'].create({
            'name': 'ts', 'project_id': self.project.id, 'date': self.DAY,
            'employee_id': self.employee.id, 'unit_amount': hours,
        })

    def _payroll_line(self, amount=-60000.0):
        """薪資傳票在成本中心上的分析明細（沒有專案）"""
        return self.env['account.analytic.line'].create({
            'name': '薪資', 'amount': amount, 'company_id': self.company.id, 'date': self.DAY,
            self.column: self.sales_dept.id,
            'account_id': False,
        })

    def test_without_setting_behaviour_unchanged(self):
        self.company.activity_cost_center_plan_id = False
        self.assertEqual(self._timesheet()[self.column], self.sales_dept)

    def test_timesheet_never_carries_cost_center(self):
        self.company.activity_cost_center_plan_id = self.plan
        ts = self._timesheet()
        self.assertFalse(ts[self.column])
        self.assertEqual(ts.account_id, self.project.account_id)
        ts.write({self.column: self.sales_dept.id})
        self.assertFalse(ts[self.column], '修改時帶回來也要清掉')

    def test_no_double_counting(self):
        """業務員月薪 6 萬、記 160h × 375：成本中心只有薪資 6 萬，專案只有工時 6 萬。"""
        self.company.activity_cost_center_plan_id = self.plan
        self._payroll_line()
        ts = self._timesheet()
        Line = self.env['account.analytic.line']
        cost_center_total = sum(Line.search([(self.column, '=', self.sales_dept.id)]).mapped('amount'))
        project_total = sum(Line.search([('account_id', '=', self.project.account_id.id)]).mapped('amount'))
        self.assertEqual(cost_center_total, -60000.0)
        self.assertEqual(ts.amount, -60000.0)
        self.assertEqual(project_total, -60000.0)

    def test_project_plan_rejected(self):
        project_plan, _others = self.env['account.analytic.plan']._get_all_plans()
        with self.assertRaises(ValidationError):
            self.company.activity_cost_center_plan_id = project_plan

    def test_coverage_report(self):
        self.company.activity_cost_center_plan_id = self.plan
        line = self._payroll_line()
        self._timesheet(80.0)  # 30,000：只覆蓋一半
        wizard = self.env['activity.cost.coverage.wizard'].create({
            'date_from': line.date, 'date_to': line.date})
        rows = wizard._compute_rows()
        self.assertEqual(rows[self.sales_dept.id][0], 60000.0)
        # 測試環境沒有人資部門分析帳戶 → 工時對不到成本中心，列在「空」那一列
        self.assertEqual(rows[False][1], 30000.0)

    def test_setup_check_reports_missing_hourly_cost(self):
        self.company.activity_cost_center_plan_id = self.plan
        no_cost = self.env['hr.employee'].create({'name': '沒設時薪'})
        self.env['account.analytic.line'].create({
            'name': 'ts', 'project_id': self.project.id,
            'employee_id': no_cost.id, 'unit_amount': 1.0,
        })
        issues = self.company._activity_cost_setup_issues()
        self.assertTrue(any('沒設時薪' in i for i in issues), issues)
