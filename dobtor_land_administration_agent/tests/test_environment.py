# -*- coding: utf-8 -*-
"""裝了地政模組之後只有一套環境：原生的選單、動作、預設視圖都換成地政的，而且沒有改寫任何原生記錄。"""
import ast

from lxml import etree

from odoo import Command
from odoo.tests import Form
from odoo.tests.common import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import convert_file
from odoo.tools.safe_eval import safe_eval

from ..models.land_environment import ACTIONS, LAND_DOMAIN, MENUS, VIEWS

L = 'dobtor_land_administration_agent.'


class EnvironmentCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))

        def user(login, groups):
            return new_test_user(cls.env, login=login, email='%s@example.com' % login, groups=groups)

        cls.handler = user('env_handler', L + 'group_land_user')
        cls.manager = user('env_manager', L + 'group_land_manager')
        cls.admin = user('env_admin', L + 'group_land_manager,base.group_system')
        cls.employee = user('env_employee', 'base.group_user')
        cls.staff = user('env_staff', 'base.group_user,project.group_project_user')
        cls.portal = user('env_portal', 'base.group_portal')
        cls.client = cls.env['res.partner'].create({'name': 'Client'})
        cls.case = cls.env['project.project'].create({
            'name': 'Case', 'project_type_id': cls.env.ref(L + 'case_type_sale').id, 'partner_id': cls.client.id})

    def _menus(self, user):
        return self.env['ir.ui.menu'].with_user(user).load_web_menus(False)

    def _tree(self, user, xmlid):
        """(名稱, [下層]) 的樹；找不到回傳 None。"""
        menus = self._menus(user)
        root = next((menu for menu in menus.values() if menu['xmlid'] == xmlid), None)

        def walk(menu):
            return (menu['name'], [walk(menus[child]) for child in menu['children']])
        return walk(root) if root else None

    def _flat(self, user, xmlid):
        """{名稱: 選單}，含所有下層。"""
        menus = self._menus(user)
        root = next(menu for menu in menus.values() if menu['xmlid'] == xmlid)
        found, todo = [], [root['id']]
        while todo:
            menu = menus[todo.pop(0)]
            found.append(menu)
            todo += menu['children']
        return found

    def _action(self, xmlid, user=None):
        return self.env['ir.actions.act_window'].with_user(user or self.handler)._for_xml_id(xmlid)

    def _view(self, name):
        return self.env.ref(L + name).id


@tagged('post_install', '-at_install')
class TestMenus(EnvironmentCase):

    def test_no_separate_application(self):
        for name in ('menu_land_root', 'menu_land_config', 'menu_land_consult', 'menu_land_case', 'menu_land_todo',
                     'menu_land_step_template', 'menu_land_todo_template', 'menu_land_case_type', 'menu_land_party_role'):
            self.assertFalse(self.env.ref(L + name, raise_if_not_found=False), name)
        names = [menu['name'] for menu in self._menus(self.handler).values() if menu['id'] == menu['appID']]
        self.assertIn('Consultations', names)
        self.assertIn('Cases', names)
        self.assertFalse({'CRM', 'Project', 'Land Cases'} & set(names))
        self.assertEqual(len(names), len(set(names)), '同名的應用程式')

    def test_consultation_menu(self):
        name, children = self._tree(self.handler, 'crm.crm_menu_root')
        self.assertEqual(name, 'Consultations')
        self.assertEqual([child[0] for child in children], ['Consultations', 'My Quotations', 'Customers', 'Reporting'])
        reports = dict(children)['Reporting']
        self.assertEqual([child[0] for child in reports], ['Consultation Analysis'])
        config = dict(self._tree(self.manager, 'crm.crm_menu_root')[1])['Configuration']
        flat = str(config)
        for expected in ('Sales Teams', 'Consultation Stages', 'Reasons for Not Engaging', 'Tags'):
            self.assertIn(expected, flat)
        for hidden in ('Pipeline', 'Lead', 'Opportunit', 'Forecast'):
            self.assertNotIn(hidden, str(self._tree(self.admin, 'crm.crm_menu_root')))

    def test_case_menu(self):
        name, children = self._tree(self.handler, 'project.menu_main_pm')
        self.assertEqual(name, 'Cases')
        self.assertEqual([child[0] for child in children], ['Needs Attention', 'Cases', 'Steps', 'Parties', 'Reporting'])
        self.assertEqual([child[0] for child in dict(children)['Steps']], ['My Steps', 'All Steps'])
        config = [child[0] for child in dict(self._tree(self.manager, 'project.menu_main_pm')[1])['Configuration']]
        self.assertEqual(config[:7], ['Step Templates', 'To-do Templates', 'Case Categories', 'Case Types', 'Party Roles', 'Case Stages', 'Step Stages'])

    def test_one_entry_per_function(self):
        """同一份資料只有一個入口，承辦、管理者、系統管理員都一樣。"""
        for user in (self.handler, self.manager, self.admin):
            for root in ('crm.crm_menu_root', 'project.menu_main_pm'):
                menus = self._flat(user, root)
                actions = [(menu['actionModel'], menu['actionID']) for menu in menus
                           if menu['actionID'] and not menu['children']]
                self.assertEqual(len(actions), len(set(actions)), (user.login, root))
                models = [self.env[model].browse(action_id).sudo().res_model for model, action_id in actions
                          if model == 'ir.actions.act_window']
                for model in ('dobtor.project.type', 'dobtor.project.template', 'mail.activity.plan', 'project.party.role'):
                    self.assertLessEqual(models.count(model), 1, (user.login, root, model))

    def test_home_of_each_application(self):
        menus = {menu['xmlid']: menu for menu in self._menus(self.handler).values()}
        self.assertEqual(menus['project.menu_main_pm']['actionID'], self._view('case_action_attention'))
        self.assertEqual(menus['crm.crm_menu_root']['actionID'], self.env.ref('crm.action_your_pipeline').id)
        self.assertEqual(menus['dobtor_mail_activity.menu_todo_root']['actionID'],
                         self.env.ref('dobtor_mail_activity.action_mail_activity_my_schedule').id)

    def test_groups_still_apply(self):
        self.assertIsNone(self._tree(self.employee, 'crm.crm_menu_root'))
        self.assertIsNone(self._tree(self.employee, 'project.menu_main_pm'))
        self.assertNotIn('Configuration', str(self._tree(self.handler, 'project.menu_main_pm')))
        self.assertNotIn('Configuration', str(self._tree(self.handler, 'crm.crm_menu_root')))

    def test_other_modules_menus_are_kept(self):
        """別的模組掛在原生「銷售」底下的選單要留著。"""
        self.env['ir.ui.menu'].create({
            'name': 'Extra', 'parent_id': self.env.ref('crm.crm_menu_sales').id, 'sequence': 50,
            'action': 'ir.actions.act_window,%d' % self.env.ref('base.action_partner_form').id})
        self.assertIn('Extra', [child[0] for child in self._tree(self.handler, 'crm.crm_menu_root')[1]])

    def test_nothing_is_written(self):
        """改的只是這次載入的結果；快取裡與資料庫裡都是原生的。"""
        Menu = self.env['ir.ui.menu'].with_user(self.handler)
        first = Menu.load_web_menus(False)
        self.assertEqual(Menu.load_web_menus(False), first, '重複載入結果相同')
        self.assertEqual(self.env.ref('crm.crm_menu_root').name, 'CRM')
        self.assertEqual(self.env.ref('project.menu_main_pm').name, 'Project')
        self.assertEqual(self.env.ref('crm.menu_crm_opportunities').parent_id, self.env.ref('crm.crm_menu_sales'))

    def test_native_upgrade_keeps_the_land_names(self):
        convert_file(self.env, 'crm', 'views/crm_menu_views.xml', {}, mode='update')
        convert_file(self.env, 'project', 'views/project_menus.xml', {}, mode='update')
        self.env.registry.clear_cache()
        self.test_consultation_menu()
        self.test_case_menu()

    def test_rules_point_to_existing_menus(self):
        """打錯或原生改名時要發現；選用模組的除外。"""
        optional = ('crm_iap_mine.',)
        for xmlid, rule in MENUS.items():
            if not xmlid.startswith(optional):
                self.assertTrue(self.env.ref(xmlid, raise_if_not_found=False), xmlid)
            if rule.get('parent'):
                self.assertTrue(self.env.ref(rule['parent']), xmlid)


@tagged('post_install', '-at_install')
class TestActions(EnvironmentCase):

    def test_every_replacement(self):
        land_ids = {self.env.ref(L + land).id for land in ACTIONS.values()}
        for native, land in ACTIONS.items():
            record = self.env.ref(native)
            self.assertNotIn(record.id, land_ids, '地政動作不可再被替換')
            result, target = self._action(native, self.manager), self._action(L + land, self.manager)
            self.assertEqual((result['id'], result['path']), (record.id, record.path), '編號與網址不變')
            for key in ('name', 'display_name', 'views', 'search_view_id', 'view_mode', 'help'):
                self.assertEqual(result[key], target[key], (native, key))
            if native not in LAND_DOMAIN and record.domain and record.domain.strip() != '[]':
                self.assertEqual(result['domain'], record.domain, native)
            else:
                self.assertEqual(result['domain'], target['domain'], native)
            context = safe_eval(result['context'], {'uid': self.manager.id, 'active_id': 1})
            self.assertIsInstance(context, dict)
            arch = self.env['ir.ui.view'].browse(target['search_view_id'][0]).get_combined_arch() if target['search_view_id'] else '<search/>'
            names = etree.fromstring(arch).xpath('//@name')
            for key in context:
                if key.startswith('search_default_'):
                    self.assertIn(key[len('search_default_'):], names, native)
            # 每個視圖都真的載得出來
            self.env[result['res_model']].with_user(self.manager).get_views(
                [(view_id, view_type) for view_id, view_type in result['views']] + [(False, 'search')])

    def test_native_definition_is_untouched(self):
        self.assertEqual(self.env.ref('project.open_view_project_all').name, 'Projects')
        self.assertEqual(self._action('project.open_view_project_all', self.portal)['name'], 'Projects', '入口網站使用者不換')

    def test_context_is_merged(self):
        merge = self.env['ir.actions.act_window']._land_merge_context
        merged = ast.literal_eval(merge(
            "{'default_type': 'opportunity', 'search_default_gone': 1, 'search_default_partner_id': 5, 'a': 1}",
            "{'a': 2, 'search_default_open': 1}", {'partner_id', 'open'}))
        self.assertEqual(merged, {
            'default_type': 'opportunity', 'search_default_partner_id': 5, 'a': 2, 'search_default_open': 1})
        self.assertEqual(
            safe_eval(merge("{'default_user_ids': [(4, uid)], 'x': active_id}", '{}', set()), {'uid': 7, 'active_id': 9}),
            {'default_user_ids': [(4, 7)], 'x': 9}, '變數要留著')
        self.assertEqual(merge('not a dict', "{'a': 1}", set()), "{'a': 1}")

    def test_not_engaged_window(self):
        """諮詢表單的「沒有委任」：視窗標題、欄位、按鈕都不是原生的「標記為已損失」，而且真的能用。"""
        lead = self.env['crm.lead'].create({'name': 'L', 'type': 'opportunity', 'user_id': self.handler.id})
        action = self._action('crm.crm_lead_lost_action')
        self.assertEqual(action['name'], 'Not Engaged')
        Wizard = self.env['crm.lead.lost'].with_user(self.handler).with_context(default_lead_ids=lead.ids)
        views = Wizard.get_views([(view_id, view_type) for view_id, view_type in action['views']])
        self.assertEqual(views['views']['form']['id'], self._view('consult_lost_view_form'))
        self.assertNotIn('Lost', ' '.join(etree.fromstring(views['views']['form']['arch']).xpath('//@string')))
        form = Form(Wizard, view=action['views'][0][0])
        form.lost_reason_id = self.env['crm.lost.reason'].search([], limit=1)
        form.save().action_lost_reason_apply()
        self.assertFalse(lead.active)
        self.assertEqual(self.env['crm.lead.lost'].with_user(self.portal).sudo().get_view(None, 'form')['id'],
                         self.env.ref('crm.crm_lead_lost_view_form').id)

    def test_partner_button_keeps_its_filter(self):
        lead = self.env['crm.lead'].create({'name': 'Ours', 'type': 'opportunity', 'partner_id': self.client.id})
        self.env['crm.lead'].create({'name': 'Theirs', 'type': 'opportunity'})
        action = self.client.with_user(self.manager).action_view_opportunity()
        self.assertEqual(self.env['crm.lead'].with_context(active_test=False).search(action['domain']), lead)
        self.assertEqual(action['views'][0][0], self._view('consult_view_kanban'))

    def test_pipeline_server_action(self):
        """CRM 的首頁是伺服器動作；沒加入團隊的人也不會看到「建立商機」。"""
        action = self.env.ref('crm.action_your_pipeline').with_user(self.handler).run()
        self.assertEqual(action['name'], 'Consultations')
        self.assertNotIn('Opportunity', action['help'])
        self.assertIn('Record the first consultation', action['help'])
        steps = self.env.ref('project.action_server_view_my_task').with_user(self.handler).run()
        self.assertEqual((steps['name'], steps['views'][0][0]), ('My Steps', self._view('step_view_list_all')))

    def test_home_action_of_old_version_still_opens(self):
        """1.0.0 的使用者可能把地政動作設成首頁。"""
        for name in ('case_action_attention', 'case_action', 'consult_action', 'party_action', 'action_land_todo'):
            self.handler.sudo().action_id = self.env.ref(L + name).id
            self.assertTrue(self._action(L + name)['views'], name)

    def test_case_tasks_button(self):
        action = self.case.with_user(self.handler).action_view_tasks()
        self.assertIn(str(self.case.id), str(action['context']) + str(action.get('domain')))
        Task = self.env['project.task'].with_user(self.handler)
        result = Task.get_views([(view_id, view_type) for view_id, view_type in action['views'] if view_type in ('list', 'form')])
        self.assertEqual(result['views']['form']['id'], self._view('step_view_form'))


@tagged('post_install', '-at_install')
class TestDefaultViews(EnvironmentCase):

    def test_defaults_and_explicit_native_views(self):
        for model, types in VIEWS.items():
            for view_type, (land, default, natives) in types.items():
                Model = self.env[model].with_user(self.manager)
                expected = self._view(land)
                if default:
                    self.assertEqual(Model.get_view(None, view_type)['id'], expected, (model, view_type))
                for native in natives:
                    native = self.env.ref(native)
                    self.assertEqual(Model.get_view(native.id, view_type)['id'], expected, native.xml_id)
                    self.assertEqual(
                        Model.with_context(**{view_type + '_view_ref': native.xml_id}).get_view(None, view_type)['id'],
                        expected, native.xml_id)

    def test_other_views_are_not_replaced(self):
        Task, Plan = self.env['project.task'].with_user(self.manager), self.env['mail.activity.plan'].with_user(self.manager)
        todo = self.env.ref('project_todo.project_task_view_todo_form')
        self.assertEqual(Task.get_view(todo.id, 'form')['id'], todo.id, '個人待辦有自己的表單')
        rows = self.env.ref(L + 'step_view_list')
        self.assertEqual(Task.with_context(list_view_ref=L + 'step_view_list').get_view(None, 'list')['id'], rows.id)
        self.assertNotEqual(Plan.get_view(None, 'form')['id'], self._view('todo_template_view_form'), '別的單據也用活動計畫')

    def test_portal_user_keeps_native_views(self):
        """視圖快取不分使用者：內部使用者先載入過，入口網站使用者也不可拿到地政的。"""
        Task = self.env['project.task']
        internal = Task.with_user(self.handler).get_view(None, 'form')['id']
        self.assertEqual(internal, self._view('step_view_form'))
        self.assertNotEqual(Task.with_user(self.portal).sudo().get_view(None, 'form')['id'], internal)
        # 同一個視圖，內部使用者先載入過，入口網站使用者看到的仍是原生用語
        sharing = self.env.ref('project.project_sharing_project_task_view_form').id

        def words(user):
            Model = Task.with_user(user).sudo()
            arch = etree.fromstring(Model.get_view(sharing, 'form')['arch'])
            return ' '.join(arch.xpath('//@string | //@placeholder')), Model.fields_get(['project_id'])['project_id']['string']
        for user, shown, hidden, label in ((self.handler, 'Step', 'Task', 'Case'), (self.portal, 'Task', 'Step', 'Project')):
            text, field = words(user)
            self.assertIn(shown, text)
            self.assertNotIn(hidden, text)
            self.assertEqual(field, label)

    def test_open_from_elsewhere(self):
        """many2one 開啟：報價單、行事曆、會議記錄上的諮詢與案件。"""
        lead = self.env['crm.lead'].create({'name': 'L', 'type': 'opportunity', 'user_id': self.handler.id})
        for record, view in ((lead, 'consult_view_form'), (self.case, 'case_view_form')):
            action = record.with_user(self.handler).get_formview_action()
            result = record.with_user(self.handler).get_views(action['views'])
            self.assertEqual(result['views']['form']['id'], self._view(view))

    def test_full_settings_are_reachable_for_managers(self):
        """少用的原生設定不可因為換了表單就找不到。"""
        step = self.env['project.task'].create({'name': 'S', 'project_id': self.case.id})
        for record, field in ((self.case, 'alias_name'), (step, 'depend_on_ids')):
            action = record.with_user(self.manager).action_open_all_settings()
            arch = record.with_user(self.manager).get_view(action['views'][0][0], 'form')['arch']
            self.assertIn('name="%s"' % field, arch)
        arch = self.case.with_user(self.handler).get_view(None, 'form')['arch']
        self.assertNotIn('action_open_all_settings', arch, '承辦看不到')

    def test_user_without_stage_group(self):
        """只有專案使用者權限、沒有「專案階段」功能的同仁：清單與表單都要開得起來。"""
        self.env.ref('base.group_user').implied_ids = [Command.unlink(self.env.ref('project.group_project_stages').id)]
        self.assertFalse(self.staff.has_group('project.group_project_stages'))
        Project = self.env['project.project'].with_user(self.staff)
        views = Project.get_views([(False, 'list'), (False, 'form'), (False, 'kanban'), (False, 'search')])['views']
        self.assertNotIn('progress_state', views['search']['arch'])
        for view_type in ('list', 'form'):
            # 只看案件自己的；內嵌的步驟清單也有 stage_id（步驟狀態），不受這個權限影響
            stage = etree.fromstring(views[view_type]['arch']).xpath("//field[@name='stage_id'][not(ancestor::field)]")
            self.assertFalse(stage, view_type)
        form = self.env['project.project'].with_user(self.manager).get_view(None, 'form')['arch']
        self.assertTrue(etree.fromstring(form).xpath("//header/field[@name='stage_id']"), '反向：有權限的看得到')
        action = self._action('project.open_view_project_all', self.staff)
        self.assertIn(self.case, Project.search(safe_eval(action['domain'])))


@tagged('post_install', '-at_install')
class TestCasesWithoutType(EnvironmentCase):
    """專案就是案件：沒有案由的（內部專案、由銷售訂單建立的）也用同一個表單，要能存檔。"""

    def test_internal_project(self):
        internal = self.env.company.internal_project_id
        self.assertTrue(internal.is_internal_project)
        form = Form(internal.with_user(self.admin))
        form.name = 'Internal renamed'
        form.user_id = self.admin
        form.save()
        self.assertEqual(internal.name, 'Internal renamed')
        self.assertNotIn(internal, self.env['project.project'].search(
            safe_eval(self._action('project.open_view_project_all')['domain'])), '內部專案不是案件')

    def test_internal_project_steps(self):
        """「所有步驟」和案件清單一致，不列內部專案；指派給自己的仍在「我的步驟」。"""
        Task = self.env['project.task']
        internal, step = Task.create([
            {'name': 'Training', 'project_id': self.env.company.internal_project_id.id, 'user_ids': self.handler.ids},
            {'name': 'Step', 'project_id': self.case.id}])
        listed = Task.search(safe_eval(self._action('project.action_view_all_task')['domain']))
        self.assertIn(step, listed)
        self.assertNotIn(internal, listed)
        mine = self._action('project.action_view_my_task')['domain']
        self.assertIn(internal, Task.with_user(self.handler).search(safe_eval(mine, {'uid': self.handler.id})))

    def test_existing_project_without_type(self):
        project = self.env['project.project'].create({'name': 'From a sales order'})
        self.assertIn(project, self.env['project.project'].search(
            safe_eval(self._action('project.open_view_project_all')['domain'])), '不可從清單上消失')
        form = Form(project.with_user(self.manager))
        form.user_id = self.manager
        form.save()
        form = Form(project.with_user(self.manager))
        form.project_type_id = self.env.ref(L + 'case_type_sale')
        with self.assertRaises(AssertionError, msg='有案由之後，委託人與卷號照規則必填'):
            form.save()

    def test_new_case_needs_type_and_client(self):
        action = self._action('project.open_view_project_all')
        Project = self.env['project.project'].with_user(self.handler).with_context(**safe_eval(action['context']))
        form = Form(Project)
        form.name = 'New'
        self.assertFalse(form.user_id, '等主管派案')
        with self.assertRaises(AssertionError):
            form.save()
        form.project_type_id = self.env.ref(L + 'case_type_sale')
        form.partner_id = self.client
        self.assertTrue(form.save())


@tagged('post_install', '-at_install')
class TestSteps(EnvironmentCase):

    def test_my_and_all_steps(self):
        Task = self.env['project.task']
        mine = Task.create({'name': 'Mine', 'project_id': self.case.id, 'user_ids': [Command.set(self.handler.ids)]})
        other = Task.create({'name': 'Other', 'project_id': self.case.id, 'user_ids': [Command.set(self.manager.ids)]})
        scope = {'uid': self.handler.id}
        my = Task.with_user(self.handler).search(safe_eval(self._action('project.action_view_my_task')['domain'], scope))
        self.assertIn(mine, my)
        self.assertNotIn(other, my)
        every = Task.with_user(self.handler).search(safe_eval(self._action('project.action_view_all_task')['domain'], scope))
        self.assertTrue(mine in every and other in every)
        arch = self.env['project.task'].with_user(self.handler).get_view(None, 'list')['arch']
        self.assertIn('name="project_id"', arch, '跨案件的清單要看得到是哪個案件')

    def test_form_keeps_sub_steps_and_timesheets(self):
        step = self.env['project.task'].create({'name': 'S', 'project_id': self.case.id})
        form = Form(step.with_user(self.manager))
        with form.child_ids.new() as line:
            line.name = 'Sub'
        form.save()
        self.assertEqual((step.child_ids.name, step.child_ids.project_id), ('Sub', self.case))
        self.assertIn('name="timesheet_ids"', step.with_user(self.manager).get_view(None, 'form')['arch'])

    def test_reports_open(self):
        for xmlid, name in (('crm.crm_opportunity_report_action', 'Consultation Analysis'),
                            ('project.action_project_task_user_tree', 'Step Analysis')):
            action = self._action(xmlid, self.manager)
            self.assertEqual(action['name'], name)
            self.env[action['res_model']].with_user(self.manager).get_views(
                [(view_id, view_type) for view_id, view_type in action['views']] + [(action['search_view_id'][0], 'search')])


@tagged('post_install', '-at_install')
class TestWebRoutes(HttpCase):
    """網頁端實際走的路徑：動作編號、網址代稱、重新整理的麵包屑、選單。"""

    def test_load(self):
        new_test_user(self.env, 'env_web', password='env_web_pw', groups=L + 'group_land_user', email='env_web@example.com')
        self.authenticate('env_web', 'env_web_pw')

        native = self.env.ref('project.open_view_project_all')
        for key in (native.id, 'project', 'project.open_view_project_all'):
            action = self.make_jsonrpc_request('/web/action/load', {'action_id': key})
            self.assertEqual((action['id'], action['path']), (native.id, 'project'))
            self.assertEqual(action['views'][0][0], self.env.ref(L + 'case_view_list').id)
        crumbs = self.make_jsonrpc_request('/web/action/load_breadcrumbs', {'actions': [{'action': 'all-tasks'}]})
        self.assertTrue(crumbs[0]['display_name'])
        menus = self.url_open('/web/webclient/load_menus/1').json()
        self.assertNotIn('CRM', [menu['name'] for menu in menus.values()])
