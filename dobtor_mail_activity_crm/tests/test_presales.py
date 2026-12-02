# -*- coding: utf-8 -*-
from datetime import date

from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPresalesCost(TransactionCase):
    """售前成本：商機預設帶團隊售前專案；工時依商機歸屬；有了自己的專案就搬過去。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.dobtor_activity_timesheet_enabled = True
        cls.default_project = cls.env['project.project'].create({
            'name': '內部', 'allow_timesheets': True})
        cls.env.company.default_timesheet_project_id = cls.default_project
        cls.presales_a = cls.env['project.project'].create({
            'name': '售前 A', 'allow_timesheets': True})
        cls.presales_b = cls.env['project.project'].create({
            'name': '售前 B', 'allow_timesheets': True})
        cls.team_a = cls.env['crm.team'].create({
            'name': '業務一部', 'presales_project_id': cls.presales_a.id})
        cls.team_b = cls.env['crm.team'].create({
            'name': '業務二部', 'presales_project_id': cls.presales_b.id})
        cls.team_none = cls.env['crm.team'].create({'name': '沒設售前'})
        cls.customer = cls.env['res.partner'].create({'name': '客戶甲', 'is_company': True})
        groups = [cls.env.ref('base.group_user').id,
                  cls.env.ref('hr_timesheet.group_hr_timesheet_user').id,
                  cls.env.ref('dobtor_mail_activity.group_activity_user').id]
        cls.user = cls.env['res.users'].create({
            'name': '業務員', 'login': 'presales_user', 'groups_id': [(6, 0, groups)]})
        cls.employee = cls.env['hr.employee'].create({
            'name': '業務員', 'user_id': cls.user.id, 'hourly_cost': 500.0})

    def _lead(self, team=None, **vals):
        return self.env['crm.lead'].create(dict({
            'name': '商機', 'type': 'opportunity', 'partner_id': self.customer.id,
            'team_id': (team or self.team_a).id,
        }, **vals))

    def _log(self, lead, hours=2.0, **act_vals):
        vals = {'summary': '拜訪', 'date_deadline': date.today(), 'user_id': self.user.id}
        if not act_vals:
            vals.update({'res_model_id': self.env['ir.model']._get_id('crm.lead'),
                         'res_id': lead.id})
        vals.update(act_vals)
        activity = self.env['mail.activity'].create(vals)
        self.env['mail.activity.done.wizard'].with_user(self.user).create({
            'activity_id': activity.id, 'actual_hours': hours,
        }).action_log_and_continue()
        return activity

    def test_new_opportunity_gets_team_presales_project(self):
        lead = self._lead()
        self.assertEqual(lead.project_id, self.presales_a)
        self.assertTrue(lead.project_is_shared)
        self.assertEqual(self._lead(team=self.team_none).project_id, self.default_project)

    def test_timesheet_attributed_to_lead(self):
        lead = self._lead()
        activity = self._log(lead)
        ts = activity.timesheet_ids
        self.assertEqual(ts.project_id, self.presales_a)
        self.assertEqual(ts.lead_id, lead)
        self.assertEqual(ts.lead_team_id, self.team_a)
        self.assertEqual(ts.lead_state, 'open')
        lead.invalidate_recordset()
        self.assertEqual(lead.presales_hours, 2.0)
        self.assertEqual(lead.presales_cost, 1000.0)

    def test_own_project_moves_presales_time(self):
        lead = self._lead()
        activity = self._log(lead)
        other = self._lead(name='別的商機')
        other_ts = self._log(other).timesheet_ids
        lead.action_create_project_from_lead()
        own = lead.project_id
        self.assertNotIn(own, self.presales_a | self.default_project)
        self.assertFalse(lead.project_is_shared)
        self.assertEqual(activity.timesheet_ids.project_id, own)
        self.assertEqual(activity.timesheet_ids.account_id, own.account_id)
        self.assertEqual(other_ts.project_id, self.presales_a, '別的商機的工時不能被搬走')
        self.assertEqual(activity._get_timesheet_project(), own, '待辦之後登錄的工時也要進新專案')
        lead.invalidate_recordset()
        self.assertEqual(lead.presales_hours, 2.0)

    def test_move_keeps_original_cost(self):
        """記工時之後調了時薪成本：搬到自己的專案時，工時成本維持記錄當時的金額。"""
        lead = self._lead()
        ts = self._log(lead).timesheet_ids
        self.assertEqual(ts.amount, -1000.0)
        self.employee.hourly_cost = 800.0
        lead.action_create_project_from_lead()
        self.assertEqual(ts.project_id, lead.project_id)
        self.assertEqual(ts.amount, -1000.0)

    def test_presales_cost_needs_viewer_group(self):
        lead = self._lead()
        self._log(lead)
        self.assertNotIn('presales_cost', lead.with_user(self.user).fields_get())

    def test_activity_on_other_document_with_lead(self):
        """關聯文件不是商機、但屬於商機的待辦（例：會議記錄產生的）也算商機的售前成本，也會被搬。"""
        lead = self._lead()
        partner_model = self.env['ir.model']._get_id('res.partner')
        activity = self._log(lead, res_model_id=partner_model, res_id=self.customer.id,
                             lead_id=lead.id)
        self.assertEqual(activity.timesheet_ids.project_id, self.presales_a)
        self.assertEqual(activity.timesheet_ids.lead_id, lead)
        lead.action_create_project_from_lead()
        self.assertEqual(activity.timesheet_ids.project_id, lead.project_id)

    def test_lost_lead(self):
        lead = self._lead()
        ts = self._log(lead).timesheet_ids
        reason = self.env['crm.lost.reason'].create({'name': '價格'})
        lead.write({'lost_reason_id': reason.id})
        lead.action_archive()
        self.assertEqual(ts.lead_state, 'lost')
        self.assertEqual(ts.lead_lost_reason_id, reason)
        self.assertEqual(ts.project_id, self.presales_a, '沒成交：工時留在售前專案')

    def test_team_change_keeps_logged_time(self):
        lead = self._lead()
        ts = self._log(lead).timesheet_ids
        lead.team_id = self.team_b
        self.assertEqual(lead.project_id, self.presales_b)
        self.assertEqual(ts.project_id, self.presales_a, '已記的工時是原團隊花的，不搬')

    def test_own_project_kept_on_team_change(self):
        lead = self._lead()
        lead.action_create_project_from_lead()
        own = lead.project_id
        lead.team_id = self.team_b
        self.assertEqual(lead.project_id, own)

    def test_quotation_prefills_own_project_only(self):
        if 'project_id' not in self.env['sale.order']._fields:
            self.skipTest('sale_project not installed')
        lead = self._lead()
        self.assertNotIn('default_project_id', lead._prepare_opportunity_quotation_context())
        lead.action_create_project_from_lead()
        self.assertEqual(lead._prepare_opportunity_quotation_context()['default_project_id'],
                         lead.project_id.id)

    def test_partner_from_lead_for_presales(self):
        """售前專案沒有客戶 → 待辦客戶取商機客戶"""
        lead = self._lead()
        activity = self.env['mail.activity'].create({
            'summary': 's', 'date_deadline': date.today(), 'lead_id': lead.id,
            'project_id': self.presales_a.id,
        })
        self.assertEqual(activity.partner_id, self.customer)


@tagged('post_install', '-at_install')
class TestSalesCostCenter(TransactionCase):
    """訂單明細依業務團隊的成本中心記分析帳戶（營收記到部門）。"""

    def test_order_line_gets_team_cost_center(self):
        plan = self.env['account.analytic.plan'].create({'name': '部門（測試）'})
        self.env.company.activity_cost_center_plan_id = plan
        center = self.env['account.analytic.account'].create({'name': '業務一部', 'plan_id': plan.id})
        team = self.env['crm.team'].create({'name': '業務一部', 'cost_center_account_id': center.id})
        product = self.env['product.product'].create({'name': '顧問服務', 'type': 'service'})
        order = self.env['sale.order'].create({
            'partner_id': self.env['res.partner'].create({'name': 'C'}).id,
            'team_id': team.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 1})],
        })
        distribution = order.order_line.analytic_distribution
        self.assertTrue(distribution)
        self.assertTrue(any(str(center.id) in key.split(',') for key in distribution), distribution)
