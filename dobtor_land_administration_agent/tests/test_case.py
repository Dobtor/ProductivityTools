# -*- coding: utf-8 -*-
from datetime import date

from lxml import etree

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, freeze_time, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.dobtor_land_administration_agent.models.project_project import GENERIC_WORDS

MODULE = 'dobtor_land_administration_agent.'


@tagged('post_install', '-at_install')
@freeze_time('2026-12-21 02:00:00')
class TestCase(TransactionCase):
    """案件表單、清單、需要處理與設定畫面。以承辦、管理者身分操作。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.handler = new_test_user(cls.env, login='case_handler', email='case_handler@example.com',
                                    tz='Asia/Taipei', groups=MODULE + 'group_land_user')
        cls.manager = new_test_user(cls.env, login='case_manager', email='case_manager@example.com',
                                    tz='Asia/Taipei', groups=MODULE + 'group_land_manager')
        cls.outsider = new_test_user(cls.env, login='case_outsider', email='case_outsider@example.com',
                                     groups='base.group_user,project.group_project_manager')
        cls.sale = cls.env.ref(MODULE + 'case_type_sale')
        cls.client, cls.seller = cls.env['res.partner'].create([{'name': '陳美玲'}, {'name': '張志遠'}])
        cls.case = cls._case('中和區房屋買賣')
        cls.env.company.resource_calendar_id.global_leave_ids.unlink()

    @classmethod
    def _case(cls, name, **vals):
        return cls.env['project.project'].with_user(cls.handler).create({
            'name': name, 'project_type_id': cls.sale.id, 'partner_id': cls.client.id, 'user_id': False,
            'company_id': cls.env.company.id, **vals})

    def _action(self, name, user=None):
        return self.env['ir.actions.act_window'].with_user(user or self.handler)._for_xml_id(MODULE + name)

    def _land(self, record, user=None):
        return record.with_user(user or self.handler).with_context(land_ui=True)

    def _form(self, record, user=None):
        return Form(self._land(record, user), view=MODULE + 'case_view_form')

    def _apply(self, case=None, **vals):
        case = self._land(case or self.case)
        wizard = self.env['dobtor.project.template.apply'].with_user(self.handler).browse(
            case.action_apply_project_template()['res_id'])
        wizard.write({'user_id': self.manager.id, 'assistant_id': self.handler.id, **vals})
        wizard.action_apply()
        self.env.invalidate_all()
        return case.case_step_ids

    def _arch(self, model, view, view_type, user=None):
        result = self.env[model].with_user(user or self.handler).with_context(land_ui=True).get_view(
            self.env.ref(MODULE + view).id, view_type)
        return etree.fromstring(result['arch'])

    def _visible(self, case, name, user=None):
        """表單上的按鈕是否看得到（同名按鈕有一個看得到就算）。"""
        form = self._form(case, user)
        return [not safe_eval(button.get('invisible') or 'False', dict(form._get_eval_context()))
                for button in form._view['tree'].xpath("//header/button[@name='%s']" % name)]

    # ===== 5.3 表單 =====

    def test_form_create_and_assign(self):
        action = self._action('case_action')
        Project = self.env['project.project'].with_user(self.handler).with_context(
            land_ui=True)
        form = Form(Project, view=MODULE + 'case_view_form')
        form.name = '新店房屋買賣'
        with self.assertRaises(AssertionError, msg='案由、主要委託人必填'):
            form.save()
        form.project_type_id = self.sale
        form.partner_id = self.client
        case = form.save()
        self.assertFalse(case.user_id, '承辦留空，等主管派案')
        self.assertFalse(case.project_ref, '立案時卷號可空白')
        self.assertEqual(case.party_ids.partner_id, self.client, '主要委託人自動成為關係人')
        form = self._form(case, self.manager)
        form.user_id = self.manager
        with self.assertRaises(AssertionError, msg='派承辦前必填卷號'):
            form.save()
        form.project_ref = 'L202612011'
        form.save()
        self.assertEqual(case.user_id, self.manager)
        self.assertNotIn('default_user_id', action['context'], '會傳進套用、交辦視窗')

    def test_general_project_not_affected(self):
        """一般專案：不必填卷號、沒有步驟階段、開啟原生表單。"""
        project = self.env['project.project'].with_user(self.outsider).create({'name': 'General'})
        self.assertTrue(project.user_id)
        self.assertFalse(project.type_ids)
        self.assertEqual(project._get_open_project_action()['views'], [(False, 'form')])
        self.assertEqual(project.with_user(self.manager)._get_open_project_action()['views'], [(False, 'form')],
                         '地政同仁開沒有案由的專案也用原生表單')
        case_action = self.case.with_user(self.outsider)._get_open_project_action()
        self.assertEqual(case_action['views'], [(False, 'form')], '不是地政同仁，也不是從地政選單進來')
        for view_type in ('form', 'list', 'kanban', 'search'):
            view = self.env['project.project'].with_user(self.outsider).get_view(view_type=view_type)
            self.assertNotEqual(self.env['ir.ui.view'].browse(view['id']).priority, 200)
        step = self.env['project.task'].get_view(view_type='list')
        self.assertNotIn('action_step_done', step['arch'])

    def test_open_case_action(self):
        form = self.env.ref(MODULE + 'case_view_form').id
        action = self.case.with_user(self.handler)._get_open_project_action()
        self.assertEqual((action['views'], action['context']), ([(form, 'form')], {'land_ui': True}))
        action = self.case.with_user(self.outsider).with_context(land_ui=True)._get_open_project_action()
        self.assertEqual(action['views'], [(form, 'form')])

    def test_buttons(self):
        self.assertEqual(self._visible(self.case, 'action_apply_project_template'), [True, False], '還沒有步驟時是主要按鈕')
        self.assertEqual(self._visible(self.case, 'action_open_case_timeline'), [False])
        self.assertEqual(self._visible(self.case, 'action_save_as_template', self.manager), [False])
        self.assertEqual(self._visible(self.case, 'action_view_leads'), [False])
        self.assertEqual(self._visible(self.case, 'action_open_channels'), [False])
        self._apply()
        self.assertEqual(self._visible(self.case, 'action_apply_project_template'), [False, True])
        gantt = 'dobtor_project' in self.env.registry._init_modules
        self.assertEqual(self._visible(self.case, 'action_open_case_timeline'), [gantt], '沒裝甘特圖時隱藏')
        self.assertEqual(self._visible(self.case, 'action_save_as_template', self.manager), [True])
        self.assertEqual(self._visible(self.case, 'action_save_as_template'), [], '承辦沒有存成範本')
        lead = self.env['crm.lead'].create({
            'name': 'L', 'type': 'opportunity', 'project_id': self.case.id, 'user_id': self.manager.id})
        self.env.invalidate_all()
        self.assertEqual(self._visible(self.case, 'action_view_leads'), [False], '看不到別人接的諮詢')
        self.assertEqual(self._visible(self.case, 'action_view_leads', self.manager), [True])
        lead.user_id = self.handler
        self.env['discuss.channel'].create({
            'name': 'C', 'channel_type': 'channel', 'project_ids': [Command.link(self.case.id)]})
        self.env.invalidate_all()
        self.assertEqual(self._visible(self.case, 'action_view_leads'), [True])
        self.assertEqual(self._visible(self.case, 'action_open_channels'),
                         ['dobtor_line_message' in self.env.registry._init_modules], '沒裝 LINE 時隱藏')

    def test_timeline(self):
        if 'dobtor_project' not in self.env.registry._init_modules:
            self.skipTest('dobtor_project is not installed')
        self._apply()
        action = self._land(self.case).action_open_case_timeline()
        self.assertEqual(action['views'][0][1], 'ganttaps')
        self.assertEqual(self.env['project.task'].search(action['domain']), self.case.tasks)
        self.assertTrue(self.case.schedule_start, '沒有排程開始日會停在計劃模式')

    def test_consultation_records(self):
        Lead = self.env['crm.lead'].with_user(self.handler)
        first = Lead.create({'name': 'One', 'type': 'opportunity', 'project_id': self.case.id, 'user_id': self.handler.id})
        action = self._land(self.case).action_view_leads()
        self.assertEqual((action['res_model'], action['res_id']), ('crm.lead', first.id))
        second = Lead.create({'name': 'Two', 'type': 'opportunity', 'project_id': self.case.id, 'user_id': self.handler.id})
        action = self._land(self.case).action_view_leads()
        self.assertFalse(action.get('res_id'))
        self.assertEqual(Lead.search(action['domain']), first | second)
        self.assertEqual(action['views'][0][1], 'list')

    def test_steps_tab(self):
        steps = self._apply()
        self.assertEqual(steps.mapped('project_id'), self.case)
        self.assertEqual(len(steps), 7)
        self.env['project.task'].with_user(self.handler).create(
            {'name': 'sub', 'parent_id': steps[0].id, 'project_id': self.case.id})
        done = steps.sorted('step_due_date')[0]
        for todo in self.env['mail.activity'].search([('res_model', '=', 'project.task'), ('res_id', '=', done.id)]):
            todo.sudo()._action_done()
        self.env.invalidate_all()
        done.action_step_done()
        self.env.invalidate_all()
        self.assertEqual(len(self.case.case_step_ids), 7, '含已完成的步驟，不含子任務')
        self.assertEqual(self.case.step_progress, '1 / 7')

    def test_step_due_date(self):
        step = self._apply()[0].with_user(self.handler)
        step.step_due_date = '2027-03-05'
        self.env.invalidate_all()
        self.assertEqual(step.step_due_date, date(2027, 3, 5))
        self.assertEqual(fields.Date.context_today(step, step._step_due()), date(2027, 3, 5))
        step.step_due_date = '2026-12-01'
        if 'date_start' in step._fields:
            self.assertLess(step.date_start, step.date_end, '提前到開始日之前，開始日一起往前')
        for view_type in ('list', 'kanban'):
            arch = self._arch('project.task', 'step_view_' + view_type, view_type)
            self.assertTrue(arch.get('default_order').startswith(step._step_due_field()), view_type)

    def test_step_form_cannot_skip_completion(self):
        """狀態列不列「完成」：完成要檢查待辦並開始下一步。"""
        self._apply()
        field = self._arch('project.task', 'step_view_form', 'form').xpath("//field[@name='stage_id']")[0]
        self.assertIn("('step_state', '!=', 'done')", field.get('domain'))

    def test_manual_step(self):
        """不用範本也能加步驟：選了案由就有地政的步驟階段。"""
        self.assertEqual(self.case.type_ids.sorted().mapped('step_state'),
                         ['todo', 'doing', 'wait_customer', 'wait_third', 'done'])
        step = self.env['project.task'].with_user(self.handler).with_context(
            default_project_id=self.case.id).create({'name': '補件', 'project_id': self.case.id})
        self.assertEqual(step.stage_id, self.env.ref(MODULE + 'step_stage_todo'))

    def test_todos_tab(self):
        steps = self._apply(todo_mode='all')
        Activity = self.env['mail.activity'].with_user(self.handler)
        on_case = Activity.create({
            'res_model_id': self.env['ir.model']._get_id('project.project'), 'res_id': self.case.id,
            'summary': '掛在案件', 'user_id': self.handler.id, 'date_deadline': '2026-12-01'})
        other = self._case('Other')
        Activity.create({
            'res_model_id': self.env['ir.model']._get_id('project.project'), 'res_id': other.id,
            'summary': '別的案件', 'user_id': self.handler.id})
        self.env.invalidate_all()
        todos = self.case.with_user(self.handler).case_todo_ids
        self.assertEqual(len(todos), 1 + sum(steps.mapped('open_activity_count')))
        self.assertEqual(todos[0], on_case, '依到期日排序')
        self.assertEqual(todos.mapped('date_deadline'), sorted(todos.mapped('date_deadline')))
        on_case.sudo()._action_done()
        self.env.invalidate_all()
        self.assertNotIn(on_case, self.case.with_user(self.handler).case_todo_ids, '只列未完成')

    def test_save_as_template(self):
        self._apply()
        action = self._land(self.case, self.manager).action_save_as_template()
        self.assertEqual(action['views'], [(self.env.ref(MODULE + 'step_template_view_form').id, 'form')])
        with self.assertRaises(AccessError):
            self._land(self.case).action_save_as_template()

    # ===== 階段 =====

    def test_standard_step_stages(self):
        stages = self.case._get_standard_step_stages()
        self.assertEqual(stages[0], self.env.ref(MODULE + 'step_stage_todo'))
        self.env.ref(MODULE + 'step_stage_wait_third').active = False
        fallback = self._case('After delete').type_ids
        self.assertEqual(set(fallback.mapped('step_state')), {'todo', 'doing', 'wait_customer', 'wait_third', 'done'},
                         '少了一個就退回共用做法')
        self.assertTrue(all(fallback.mapped('active')))

    def test_case_stages_hide_native(self):
        native = self.env.ref('project.project_project_stage_1', raise_if_not_found=False)
        if not native:
            native = self.env['project.project.stage'].create({'name': 'Native', 'sequence': 15})
            self.env['ir.model.data'].create({
                'module': 'project', 'name': 'project_project_stage_1', 'model': native._name, 'res_id': native.id})
        added = self.env['project.project.stage'].create({'name': '待補件', 'sequence': 2})
        case = self._land(self.case)
        self.assertIn(added, case.case_stage_ids, '使用者新增的階段要看得到')
        self.assertIn(self.env.ref(MODULE + 'case_stage_running'), case.case_stage_ids)
        self.assertNotIn(native, case.case_stage_ids)
        Project = self.env['project.project'].with_user(self.handler)
        groups = Project.with_context(land_ui=True)._group_expand_case_stage(native.browse(), [])
        self.assertNotIn(native, groups)
        self.assertIn(added, groups)
        self.assertIn(native, Project._group_expand_case_stage(native.browse(), []), '一般專案的分組不變')
        native.progress_state = 'running'
        self.env.invalidate_all()
        self.assertIn(native, case.case_stage_ids, '替它設了追蹤狀態就視為要用')
        native.progress_state = False
        self.case.stage_id = native
        self.env.invalidate_all()
        self.assertIn(native, case.case_stage_ids, '目前所在的階段一定列出')

    # ===== 5.4 清單與搜尋 =====

    def _search(self, text, user=None):
        arch = self._arch('project.project', 'case_view_search', 'search', user)
        domain = arch.xpath("//field[@name='name']")[0].get('filter_domain')
        return self.env['project.project'].with_user(user or self.handler).search(
            safe_eval(domain, {'self': text}) + [('project_type_id', '!=', False)])

    def test_search(self):
        self.case.project_ref = 'L202612008'
        role = self.env.ref(MODULE + 'party_role_03')
        self.env['project.party'].create([
            {'project_id': self.case.id, 'partner_id': self.seller.id, 'role_id': role.id},
            {'project_id': self.case.id, 'contact_name': '王小明', 'role_id': role.id}])
        other = self._case('新店', partner_id=self.env['res.partner'].create({'name': 'Z'}).id)
        for text in ('L202612008', '中和區', '陳美玲', '張志遠', '王小明'):
            self.assertEqual(self._search(text), self.case, text)
        self.assertEqual(self._search('新店'), other)
        self.assertFalse(self._search('查無此人'))

    def test_filters(self):
        arch = self._arch('project.project', 'case_view_search', 'search')
        domains = {node.get('name'): safe_eval(node.get('domain'), {'uid': self.handler.id})
                   for node in arch.xpath('//filter[@domain]')}
        Project = self.env['project.project'].with_user(self.handler)

        def found(name):
            return self.case in Project.search(domains[name])
        self.assertTrue(found('open') and found('unassigned') and found('waiting_internal'))
        self.assertFalse(found('mine') or found('waiting_customer') or found('waiting_third'))
        self.case.user_id = self.handler
        steps = self._apply(user_id=self.handler.id)
        current = self.case._current_step()
        self.assertIn(current, steps)
        current.stage_id = self.env.ref(MODULE + 'step_stage_wait_customer')
        self.assertTrue(found('mine') and found('waiting_customer'))
        self.assertFalse(found('unassigned') or found('waiting_internal'))
        current.stage_id = self.env.ref(MODULE + 'step_stage_wait_third')
        self.assertTrue(found('waiting_third'))
        self.case.stage_id = self.env.ref(MODULE + 'case_stage_paused')
        self.assertTrue(found('open'), '暫停仍是未結案')
        for stage in ('case_stage_closed', 'case_stage_archived'):
            self.case.stage_id = self.env.ref(MODULE + stage)
            self.assertFalse(found('open'), stage)
        groups = Project.read_group([('project_type_id', '!=', False)], ['waiting_for'], ['waiting_for'])
        self.assertTrue(groups)

    def test_case_action(self):
        action = self._action('case_action')
        self.assertIn("'search_default_open': 1", action['context'])
        self.assertIn("'search_default_group_stage': 1", action['context'])
        general = self.env['project.project'].create({'name': 'General'})
        cases = self.env['project.project'].search(safe_eval(action['domain']))
        self.assertIn(self.case, cases)
        self.assertNotIn(general, cases)
        arch = self._arch('project.project', 'case_view_list', 'list')
        self.assertEqual([node.get('name') for node in arch], [
            'project_ref', 'name', 'project_type_id', 'user_id', 'step_progress', 'waiting_for', 'next_summary',
            'next_user_id', 'next_date', 'action_delegate_activity'], '欄位順序依規格')

    # ===== 5.5 需要處理 =====

    def test_attention(self):
        action = self._action('case_action_attention')
        Project = self.env['project.project'].with_user(self.handler).with_context(land_ui=True)
        domain = safe_eval(action['domain'])
        late = self._case('逾期')
        self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('project.project'), 'res_id': late.id,
            'summary': 'x', 'date_deadline': '2026-12-18', 'user_id': self.handler.id})
        fine = self._case('正常', user_id=self.handler.id)
        general = self.env['project.project'].create({'name': 'General', 'user_id': False})
        self.env.invalidate_all()
        listed = Project.search(domain)
        self.assertIn(self.case, listed)
        self.assertIn(late, listed)
        self.assertNotIn(fine, listed)
        self.assertNotIn(general, listed, '沒有案由的專案不列')
        groups = Project.with_context(read_group_expand=True).read_group(domain, ['attention'], ['attention'])
        self.assertEqual([g['attention'] for g in groups][:2], ['overdue', 'unassigned'], '依優先順序')
        late.stage_id = self.env.ref(MODULE + 'case_stage_closed')
        self.env.invalidate_all()
        self.assertNotIn(late, Project.search(domain), '結案不列')

    def test_home_is_attention(self):
        menus = self.env['ir.ui.menu'].search([('parent_id', '=', self.env.ref(MODULE + 'menu_land_root').id)])
        self.assertEqual(menus.sorted('sequence')[0], self.env.ref(MODULE + 'menu_land_attention'))

    # ===== 設定畫面 =====

    def test_templates(self):
        form = Form(self.env['dobtor.project.template'].with_user(self.manager).with_context(land_ui=True),
                    view=MODULE + 'step_template_view_form')
        form.name = 'T'
        form.project_type_id = self.sale
        for name in ('step_plan_sale_1', 'step_plan_sale_2'):
            with form.line_ids.new() as line:
                line.plan_id = self.env.ref(MODULE + name)
        self.assertEqual(form.save().line_ids.mapped(lambda l: (l.basis, l.offset_days)), [('start', 0), ('prev', 1)])
        form = Form(self.env['mail.activity.plan'].with_user(self.manager).with_context(
            land_ui=True, default_res_model='project.task'), view=MODULE + 'todo_template_view_form')
        form.name = '送件'
        with form.template_ids.new() as line:
            line.summary = '核對'
            line.delay_count = 1
        todo = form.save().template_ids
        self.assertEqual((todo.delay_unit, todo.delay_from, todo.responsible_type),
                         ('workdays', 'after_plan_date', 'project_assistant'))
        self.assertIn(self.env.ref(MODULE + 'project_template_sale'), self.sale.template_ids)
        with self.assertRaises(AccessError):
            self.sale.with_user(self.handler).name = 'X'

    def test_config_menus_for_managers_only(self):
        Menu = self.env['ir.ui.menu']
        config = [self.env.ref(MODULE + name).id for name in (
            'menu_land_step_template', 'menu_land_todo_template', 'menu_land_case_type')]
        self.assertFalse(set(config) & set(Menu.with_user(self.handler)._visible_menu_ids()))
        self.assertTrue(set(config) <= set(Menu.with_user(self.manager)._visible_menu_ids()))

    # ===== 用語 =====

    def _wording_problems(self, model, view, view_type):
        """畫面上看得到的文字：標籤、提示、說明、按鈕、選項。"""
        problems = []
        # 網頁端載入視圖時不送 land_ui，這裡也不可以帶
        Model = self.env[model].with_user(self.manager).with_context(lang='en_US')
        result = Model.get_views([(self.env.ref(MODULE + view).id, view_type)])
        names = {name: data['fields'] for name, data in result['models'].items()}

        def check(where, text):
            if text and GENERIC_WORDS.search(str(text)):
                problems.append((view, where, text))

        def walk(node, current):
            if not isinstance(node.tag, str):
                return
            hidden = node.get('invisible') in ('1', 'True') or node.get('column_invisible') in ('1', 'True')
            if hidden:
                return
            for attribute in ('string', 'help', 'placeholder', 'title', 'confirm'):
                check('%s/%s' % (node.get('name') or node.tag, attribute), node.get(attribute))
            check(node.tag, node.text)
            for child in node:
                check(child.tag, child.tail)
            if node.tag == 'field':
                info = names.get(current, {}).get(node.get('name'), {})
                if not node.get('string'):
                    check(node.get('name') + '/label', info.get('string'))
                if not node.get('help'):
                    check(node.get('name') + '/tooltip', info.get('help'))
                for _value, label in info.get('selection') or []:
                    check(node.get('name') + '/option', label)
                current = info.get('relation') or current
            for child in node:
                walk(child, current)
        walk(etree.fromstring(result['views'][view_type]['arch']), model)
        return problems

    def test_wording(self):
        views = [
            ('project.project', 'case_view_form', 'form'), ('project.project', 'case_view_list', 'list'),
            ('project.project', 'case_view_search', 'search'), ('project.project', 'case_view_kanban', 'kanban'),
            ('project.task', 'step_view_kanban', 'kanban'), ('project.task', 'step_view_list', 'list'), ('project.task', 'step_view_form', 'form'),
            ('dobtor.project.template.apply', 'case_template_apply_view_form', 'form'),
            ('dobtor.project.template', 'step_template_view_form', 'form'),
            ('dobtor.project.template', 'step_template_view_list', 'list'),
            ('dobtor.project.template', 'step_template_view_search', 'search'),
            ('mail.activity.plan', 'todo_template_view_form', 'form'),
            ('mail.activity.plan', 'todo_template_view_list', 'list'),
            ('mail.activity.plan', 'todo_template_view_search', 'search'),
            ('dobtor.project.type', 'case_type_view_list', 'list'),
            ('dobtor.project.type', 'case_type_view_search', 'search')]
        problems = [problem for view in views for problem in self._wording_problems(*view)]
        for name in ('case_action', 'case_action_attention', 'step_template_action', 'todo_template_action', 'case_type_action'):
            action = self.env.ref(MODULE + name)
            problems += [(name, 'action', text) for text in (action.name, action.help) if GENERIC_WORDS.search(str(text or ''))]
        self.assertFalse(problems)

    def test_land_wording_without_context(self):
        """網頁端的呼叫方式：只有視圖編號，子視圖用 list_view_ref。"""
        Project = self.env['project.project'].with_user(self.handler).with_context(lang='en_US')
        land = Project.get_views([(self.env.ref(MODULE + 'case_view_list').id, 'list')])
        options = dict(land['models']['project.project']['fields']['waiting_for']['selection'])
        self.assertEqual((options['internal'], options['third_party']), ('Our Office', 'Authority'))
        general = Project.get_views([(False, 'list')])
        self.assertEqual(
            dict(general['models']['project.project']['fields']['waiting_for']['selection'])['internal'], 'Us')
        steps = self.env['project.task'].with_user(self.handler).with_context(
            list_view_ref=MODULE + 'step_view_list').get_views([(False, 'list')])
        self.assertIn('action_step_done', steps['views']['list']['arch'])

    def test_wording_only_in_land_ui(self):
        """選項與提示只在地政畫面換說法。"""
        Project = self.env['project.project'].with_user(self.handler).with_context(lang='en_US')
        land = Project.with_context(land_ui=True).fields_get(['waiting_for', 'privacy_visibility', 'tasks'])
        general = Project.fields_get(['waiting_for', 'privacy_visibility', 'tasks'])
        self.assertEqual(dict(land['waiting_for']['selection'])['internal'], 'Our Office')
        self.assertEqual(dict(general['waiting_for']['selection'])['internal'], 'Us')
        self.assertTrue(general['privacy_visibility']['help'])
        self.assertFalse(land['privacy_visibility']['help'])
        self.assertTrue(general['tasks']['searchable'])
        self.assertFalse(land['tasks']['searchable'], '名稱夾帶任務字樣的欄位不列在自訂篩選')

    # ---------------- 畫面走查（7.3）----------------
    def test_list_tooltips_use_view_labels(self):
        """清單標題的提示來自欄位原文，地政畫面要換成視圖上的名稱。"""
        views = [(self.env.ref(MODULE + 'case_view_list').id, 'list')]
        info = self.env['project.project'].with_user(self.handler).get_views(views)
        fields_info = info['models']['project.project']['fields']
        self.assertEqual(fields_info['project_ref']['string'], 'Case No.')
        self.assertEqual(fields_info['user_id']['string'], 'Handler')
        native = self.env['project.project'].with_user(self.handler).get_views([(False, 'list')])
        self.assertEqual(native['models']['project.project']['fields']['user_id']['string'], 'Project Manager')

    def test_chatter_wording(self):
        case = self.env['project.project'].with_user(self.manager).create({
            'name': 'Wording', 'project_type_id': self.env.ref(MODULE + 'case_type_sale').id})
        self.assertIn('Case opened', case.message_ids.mapped('body')[-1])
        plain = self.env['project.project'].with_user(self.outsider).create({'name': 'Plain'})
        self.assertNotIn('Case opened', ''.join(plain.message_ids.mapped('body')))
        self.env.flush_all()
        self.cr.precommit.run()
        case.project_ref = 'L-W1'
        self.env.flush_all()
        self.cr.precommit.run()
        values = case.message_ids.sudo().tracking_value_ids.filtered(lambda v: v.field_id.name == 'project_ref')
        self.assertTrue(values)
        self.assertEqual(values.with_user(self.manager).sudo()._tracking_value_format()[0]['changedField'], 'Case No.')
        self.assertEqual(
            values.with_user(self.outsider).sudo()._tracking_value_format()[0]['changedField'], 'Project Number')

    def test_contact_button_wording(self):
        partner = self.env['res.partner'].create({'name': 'Tooltip'})
        land, other = (partner.with_user(user).action_view_related_projects() for user in (self.handler, self.outsider))
        self.assertTrue(land['context'].get('land_ui'))
        self.assertFalse(other['context'].get('land_ui'))
        arch = {user: self.env['res.partner'].with_user(user).get_view(
            self.env.ref('base.view_partner_form').id, 'form')['arch'] for user in (self.handler, self.outsider)}
        self.assertIn('Related Cases', arch[self.handler])
        self.assertNotIn('Related Projects', arch[self.handler])
        self.assertIn('Related Projects', arch[self.outsider])

    def test_parties_are_cards_on_mobile(self):
        """手機上關係人用卡片與表單，電腦維持清單直接填。"""
        view = self.env.ref(MODULE + 'case_view_form').id
        for mobile, tag in ((False, 'list'), (True, 'kanban')):
            arch = etree.fromstring(self.env['project.project'].with_user(self.handler).get_view(
                view, 'form', mobile=mobile)['arch'])
            self.assertTrue(arch.xpath("//field[@name='party_ids']/%s" % tag))
