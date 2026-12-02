# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCostVisibility(TransactionCase):
    """工時成本金額只給「工時成本：可看金額」群組（畫面與報表層）。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        base = [cls.env.ref('base.group_user').id,
                cls.env.ref('hr_timesheet.group_hr_timesheet_approver').id,
                cls.env.ref('project.group_project_manager').id]
        cls.approver = cls.env['res.users'].create({
            'name': '核准者', 'login': 'cost_vis_approver', 'groups_id': [(6, 0, base)]})
        cls.viewer = cls.env['res.users'].create({
            'name': '可看金額', 'login': 'cost_vis_viewer', 'groups_id': [(6, 0, base + [
                cls.env.ref('dobtor_mail_activity_project.group_timesheet_cost_viewer').id])]})

    def _fields_in(self, user, model, xmlid, view_type):
        view = self.env.ref(xmlid)
        arch = self.env[model].with_user(user).get_view(view.id, view_type)['arch']
        return arch

    def test_timesheet_views_hide_amount(self):
        for xmlid, vtype in (('hr_timesheet.view_hr_timesheet_line_graph', 'graph'),
                             ('hr_timesheet.view_hr_timesheet_line_pivot', 'pivot')):
            hidden = self._fields_in(self.approver, 'account.analytic.line', xmlid, vtype)
            shown = self._fields_in(self.viewer, 'account.analytic.line', xmlid, vtype)
            self.assertNotIn('name="amount"', hidden, xmlid)
            self.assertIn('name="amount"', shown, xmlid)

    def test_report_hides_amount(self):
        Report = self.env['timesheets.analysis.report']
        hidden = Report.with_user(self.approver).get_view(view_type='pivot')['arch']
        shown = Report.with_user(self.viewer).get_view(view_type='pivot')['arch']
        if 'name="amount"' in shown:
            self.assertNotIn('name="amount"', hidden)

    def test_accounting_analytic_view_untouched(self):
        """會計的分析明細畫面不受影響（金額照常顯示）。"""
        view = self.env.ref('analytic.view_account_analytic_line_tree')
        arch = self.env['account.analytic.line'].with_user(self.approver).get_view(view.id, 'list')['arch']
        self.assertIn('name="amount"', arch)

    def test_profitability_panel(self):
        vals = {'name': 'P'}
        if 'allow_billable' in self.env['project.project']._fields:
            vals['allow_billable'] = True   # sale_project：可計費專案才有獲利面板
        project = self.env['project.project'].create(vals)
        self.assertFalse(project.with_user(self.approver)._show_profitability())
        self.assertTrue(project.with_user(self.viewer)._show_profitability())
