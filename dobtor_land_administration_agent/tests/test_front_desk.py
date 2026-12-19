# -*- coding: utf-8 -*-
"""櫃檯與帳號：用電話找客戶、新帳號的預設權限、承辦打開待辦、報表與設定頁的用語。"""
from lxml import etree

from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged

L = 'dobtor_land_administration_agent.'


@tagged('post_install', '-at_install')
class TestFrontDesk(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.env.company.country_id = cls.env.ref('base.tw')
        cls.handler = new_test_user(
            cls.env, login='desk_handler', email='desk_handler@example.com', groups=L + 'group_land_user')
        cls.Partner = cls.env['res.partner'].with_user(cls.handler)

    def test_phone_search(self):
        """0912… 和 +886 912… 是同一支；存哪一種、輸入哪一種都找得到。"""
        stored = self.env['res.partner'].create([
            {'name': 'International', 'phone': '+886 912 345 678'}, {'name': 'Local', 'phone': '0912-345-678'},
            {'name': 'Landline', 'phone': '02-2345-6789'}])
        both = stored[:2]
        for text in ('0912345678', '0912-345-678', '0912 345', '+886912345678', '+886 912 345 678', '912345678'):
            self.assertEqual(self.Partner.search([('phone_mobile_search', 'ilike', text)]) & stored, both, text)
            self.assertEqual(self.Partner.search([('display_name', 'ilike', text)]) & stored, both, text)
        self.assertEqual(self.Partner.search([('phone_mobile_search', 'ilike', '0223456789')]) & stored, stored[2])
        self.assertIn(stored[0].id, [row[0] for row in self.Partner.name_search('0912345678')], '選客戶的欄位')
        lead = self.env['crm.lead'].create({'name': 'Ask', 'phone': '+886 912 345 678', 'user_id': self.handler.id})
        self.assertIn(lead, self.env['crm.lead'].with_user(self.handler).search([('phone_mobile_search', 'ilike', '0912345678')]))

    def test_phone_search_leaves_the_rest_alone(self):
        numbered = self.env['res.partner'].create({'name': '1234 Trading'})
        self.assertIn(numbered, self.Partner.search([('display_name', 'ilike', '1234')]))
        self.assertTrue(self.Partner.search([('phone_mobile_search', '=', False)], limit=1))
        self.Partner.search([('phone_mobile_search', 'not ilike', '0912345678')], limit=1)
        self.env.company.country_id = False
        self.Partner.search([('phone_mobile_search', 'ilike', '0912345678')], limit=1)

    def test_new_users_are_handlers(self):
        """新帳號預設是承辦，不是各功能的管理員，也不能匯出。"""
        user = self.env['res.users'].create({'name': 'New', 'login': 'desk_new'})
        self.assertTrue(user.has_group(L + 'group_land_user'))
        for group in (L + 'group_land_manager', 'project.group_project_manager', 'sales_team.group_sale_manager',
                      'sales_team.group_sale_salesman_all_leads', 'base.group_allow_export', 'base.group_system'):
            self.assertFalse(user.has_group(group), group)
        defaults = self.env['res.users']._default_groups()
        self.assertEqual(defaults, defaults | defaults.trans_implied_ids, '包含的權限要一起帶出，否則表單會警告不一致')
        form = Form(self.env['res.users'], view='base.view_users_form')
        form.name, form.login = 'From form', 'desk_form'
        created = form.save()
        self.assertTrue(created.has_group(L + 'group_land_user'))
        self.assertFalse(created.has_group('project.group_project_manager'))

    def test_handler_opens_a_todo(self):
        """承辦沒有工時權限，從每週待辦點卡片要打得開。"""
        self.env.company.dobtor_activity_timesheet_enabled = True
        case = self.env['project.project'].create({'name': 'Case', 'privacy_visibility': 'employees'})
        step = self.env['project.task'].create({'name': 'Step', 'project_id': case.id})
        todo = self.env['mail.activity'].create({
            'summary': 'Collect', 'user_id': self.handler.id, 'res_id': step.id,
            'res_model_id': self.env['ir.model']._get_id('project.task'),
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id}).with_user(self.handler)
        self.assertFalse(self.env['account.analytic.line'].with_user(self.handler).has_access('read'))
        self.assertEqual(Form(todo, view=L + 'land_todo_view_form').summary, 'Collect')

    def test_remaining_wording(self):
        """報表、階段、設定頁與動作選單。"""
        env = self.env(user=self.env.ref('base.user_admin').id, context={'lang': 'en_US'})

        def words(model, xmlid, view_type):
            arch = env[model].get_view(env.ref(xmlid).id, view_type)['arch']
            return set(etree.fromstring(arch).xpath('//@string'))
        report = words('crm.lead', 'crm.crm_opportunity_report_view_search', 'search')
        self.assertLessEqual({'Engaged', 'Not Engaged', 'Reason for Not Engaging', 'Received By'}, report)
        self.assertFalse({'Won', 'Lost', 'Lost Reason', 'Salesperson'} & report)
        self.assertEqual(env['crm.stage'].fields_get(['is_won'])['is_won']['string'], 'Means Engaged')
        self.assertFalse({'CRM', 'Project'} & words('res.config.settings', 'base.res_config_settings_view_form', 'form'))
        names = [action['name'] for actions in env['ir.actions.actions'].get_bindings('crm.lead').values()
                 for action in actions]
        self.assertFalse({'Mark Lost', 'Enrich'} & set(names), names)
        portal = new_test_user(self.env, login='desk_portal', email='desk_portal@example.com', groups='base.group_portal')
        self.assertEqual(self.env['land.terms'].with_user(portal)._replace_for('crm.lead', 'Won'), 'Won')

    def test_step_analysis_excludes_the_internal_project(self):
        action = self.env['ir.actions.act_window'].with_user(self.handler)._for_xml_id('project.action_project_task_user_tree')
        self.assertIn('is_internal_project', action['domain'])
        self.env['report.project.task.user'].with_user(self.handler).search_count(
            [('project_id.is_internal_project', '=', False)])
