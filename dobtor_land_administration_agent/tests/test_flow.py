# -*- coding: utf-8 -*-
"""地政流程：用安裝時的範本資料，以承辦（非管理員）身分走「套用範本 → 交辦 → 完成」。

各功能的細節測試在提供功能的模組；這裡只測接在一起、而且用承辦帳號時仍然成立的部分。
"""
import re
from datetime import date, timedelta

from lxml import etree

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, freeze_time, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .common import without_land_terms

L = 'dobtor_land_administration_agent.'
START = date(2026, 12, 21)  # 週一
HOLIDAYS = (date(2026, 12, 25), date(2027, 1, 1))


class LandFlow(TransactionCase):
    """共用準備與操作，沒有測試。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.assistant, cls.agent, cls.outsider = (
            new_test_user(cls.env, login, groups=L + 'group_land_user', email='%s@example.com' % login, tz='Asia/Taipei')
            for login in ('flow_assistant', 'flow_agent', 'flow_outsider'))
        cls.boss = new_test_user(
            cls.env, 'flow_boss', groups=L + 'group_land_manager', email='flow_boss@example.com', tz='Asia/Taipei')
        calendar = cls.env['resource.calendar'].create({
            'name': 'Mon-Fri', 'tz': 'Asia/Taipei', 'company_id': cls.env.company.id})
        calendar.global_leave_ids.unlink()
        cls.env.company.resource_calendar_id = calendar
        cls.env['resource.calendar.leaves'].create([{
            'name': 'Holiday', 'calendar_id': calendar.id, 'company_id': cls.env.company.id,
            'date_from': '%s 16:00:00' % (day - timedelta(days=1)), 'date_to': '%s 15:59:59' % day,
        } for day in HOLIDAYS])
        cls.sale = cls.env.ref(L + 'case_type_sale')
        cls.inheritance = cls.env.ref(L + 'case_type_inheritance')

    def _role(self, name):
        role = self.env['project.party.role'].with_context(lang='en_US').search([('name', '=', name)], limit=1)
        self.assertTrue(role, name)
        return role

    def _partner(self, name):
        return self.env['res.partner'].create({'name': name})

    def _consult(self, name, partner, case_type=None, user=None):
        user = user or self.assistant
        return self.env['crm.lead'].with_user(user).with_context(land_ui=True).create({
            'name': name, 'type': 'opportunity', 'partner_id': partner.id, 'user_id': user.id,
            'project_type_id': (case_type or self.sale).id})

    def _engage(self, lead):
        return self.env['project.project'].with_user(lead.env.user).browse(lead.action_engage()['res_id'])

    def _case(self, name='Case', partner=None, case_type=None, **vals):
        case = self._engage(self._consult(name, partner or self._partner('%s client' % name), case_type))
        case.write({'user_id': self.agent.id, 'assistant_id': self.assistant.id, 'date_start': START,
                    'date': date(2027, 12, 31), **vals})
        return case

    def _apply(self, case, **vals):
        """套用案由的預設範本，回傳步驟。"""
        wizard = self.env['dobtor.project.template.apply'].with_user(case.env.user).browse(
            case.action_apply_project_template()['res_id'])
        wizard.write(vals)
        wizard.action_apply()
        self.env.invalidate_all()
        return case._step_tasks()

    def _todos(self, record):
        return self.env['mail.activity'].with_user(record.env.user).search(
            [('res_model', '=', record._name), ('res_id', '=', record.id)], order='id')

    def _counts(self, steps):
        self.env.invalidate_all()
        return [len(self._todos(step)) for step in steps]

    def _states(self, steps):
        return [step.stage_id.step_state for step in steps]

    def _complete(self, todo):
        """和畫面一樣：按完成，再按完成視窗的按鈕。"""
        action = todo.with_context(land_ui=True).action_done_wizard()
        self.env[action['res_model']].with_user(todo.env.user).with_context(**action['context']).create({}).action_done()
        self.env.invalidate_all()

    def _finish(self, step):
        for todo in self._todos(step):
            self._complete(todo)
        step.action_step_done()
        self.env.invalidate_all()

    def _open(self, action, user=None):
        return Form(self.env[action['res_model']].with_user(user or self.assistant).with_context(**action['context']),
                    view=action['views'][0][0])

    def _delegate(self, form):
        return self.env['mail.activity'].with_user(self.assistant).browse(
            form.save().action_create_todo()['infos']['activity_id'])


@tagged('post_install', '-at_install')
@freeze_time('2026-12-21 02:00:00')
class TestLandFlow(LandFlow):

    def test_step_lifecycle(self):
        """只建第一步的待辦；有待辦時擋下；完成後提示確認步驟；按完成才輪到下一步。"""
        case = self._case()
        steps = self._apply(case)
        expected = [len(step.activity_plan_id.template_ids) for step in steps]
        self.assertTrue(all(expected), '前提：範本的每個步驟都有待辦')
        self.assertEqual(self._counts(steps), [expected[0]] + [0] * 6)
        self.assertEqual(self._todos(steps[0]).user_id, self.agent | self.assistant, '依角色分派')
        with self.assertRaisesRegex(UserError, str(expected[0])):
            steps[0].action_step_done()
        for todo in self._todos(steps[0]):
            self.assertEqual(case.next_activity_id, todo)
            self._complete(todo)
        self.assertFalse(case.next_activity_id)
        self.assertIn(steps[0].name, case.next_summary)
        self.assertEqual(self._counts(steps), [0] * 7, '待辦都完成不等於步驟完成')
        steps[0].action_step_done()
        self.assertEqual(self._counts(steps), [0, expected[1]] + [0] * 5)
        self.assertEqual(self._states(steps), ['done', 'doing'] + ['todo'] * 5)
        self.assertEqual(case.step_progress, '1 / 7')

    def test_all_at_once(self):
        """一次套用：只有第一步進行中；輪到下一步時不重複建立。"""
        steps = self._apply(self._case(), todo_mode='all')
        expected = [len(step.activity_plan_id.template_ids) for step in steps]
        self.assertEqual(self._counts(steps), expected)
        self.assertEqual(self._states(steps), ['doing'] + ['todo'] * 6)
        self._finish(steps[0])
        self.assertEqual(self._counts(steps), [0] + expected[1:], '已建立的不重複')
        self.assertEqual(self._states(steps), ['done', 'doing'] + ['todo'] * 5)

    def test_delegate_targets(self):
        """交辦視窗：預設目前步驟；不選步驟掛案件；從步驟交辦掛該步驟。"""
        case = self._case()
        steps = self._apply(case)
        self._finish(steps[0])
        other = self._case('Other')
        form = self._open(case.with_context(land_ui=True).action_delegate_activity())
        self.assertEqual(form.task_id, steps[1])
        form.summary = 'On the current step'
        todo = self._delegate(form)
        self.assertEqual((todo.res_model, todo.res_id, todo.project_id), ('project.task', steps[1].id, case))
        form = self._open(case.with_context(land_ui=True).action_delegate_activity())
        form.summary, form.task_id = 'On the case', self.env['project.task']
        todo = self._delegate(form)
        self.assertEqual((todo.res_model, todo.res_id, todo.project_id), ('project.project', case.id, case))
        form = self._open(steps[3].with_context(land_ui=True).action_delegate_activity())
        form.summary = 'On the fourth step'
        todo = self._delegate(form)
        self.assertEqual((todo.res_model, todo.res_id, todo.project_id), ('project.task', steps[3].id, case))
        self.assertFalse(self._todos(other), '別的案件不受影響')

    def test_handler_keeps_parties_in_consultation(self):
        """立案後，承辦仍可在諮詢維護同一份關係人。"""
        lead = self._consult('Keep', self._partner('Keep client'))
        case = self._engage(lead)
        with Form(lead, view=L + 'consult_view_form') as form:
            with form.project_party_ids.new() as line:
                line.contact_name = 'Opposite side'
                line.role_id = self._role('相對人')
        self.assertIn('Opposite side', case.party_ids.mapped('contact_name'))
        case.write({'party_ids': [Command.create({'contact_name': 'From case', 'role_id': self._role('代理人').id})]})
        self.env.invalidate_all()
        self.assertIn('From case', lead.project_party_ids.mapped('contact_name'))

    def test_step_buttons(self):
        """步驟清單與表單的按鈕：完成步驟要已開始、沒有未完成待辦；完成後都不出現。"""
        steps = self._apply(self._case())

        def visible(step, view_type):
            view = self.env.ref('%sstep_view_%s' % (L, view_type))
            arch = etree.fromstring(step.get_view(view.id, view_type)['arch'])
            self.env.invalidate_all()
            values = {name: step[name] for name in ('state', 'step_started', 'open_activity_count')}
            return {button.get('name') for button in arch.iter('button')
                    if not safe_eval(button.get('invisible') or 'False', values)}

        delegate = {'action_delegate_activity', 'action_step_apply_plan'}
        self.assertEqual(visible(steps[0], 'list'), delegate, '還有待辦')
        self.assertEqual(visible(steps[0], 'form'), set())
        for todo in self._todos(steps[0]):
            self._complete(todo)
        self.assertEqual(visible(steps[0], 'list'), delegate | {'action_step_done'})
        self.assertEqual(visible(steps[0], 'form'), {'action_step_done'})
        self.assertEqual(visible(steps[1], 'list'), delegate, '還沒輪到')
        steps[0].action_step_done()
        self.assertEqual(visible(steps[0], 'list') | visible(steps[0], 'form'), set())

    def test_delegate_button_on_case(self):
        """表單要先存檔才能交辦；清單每一列都能交辦，開的是地政視窗。"""
        case = self._case()
        Case = self.env['project.project'].with_user(self.assistant)
        form = etree.fromstring(Case.get_view(self.env.ref(L + 'case_view_form').id, 'form')['arch'])
        button, = form.xpath("//header/button[@name='action_delegate_activity']")
        self.assertTrue(safe_eval(button.get('invisible'), {'id': False}))
        self.assertFalse(safe_eval(button.get('invisible'), {'id': case.id}))
        rows = etree.fromstring(Case.get_view(self.env.ref(L + 'case_view_list').id, 'list')['arch'])
        button, = rows.xpath("./button[@name='action_delegate_activity']")
        self.assertFalse(button.get('invisible'))
        action = case.with_context(land_ui=True).action_delegate_activity()
        self.assertEqual(action['views'][0][0], self.env.ref(L + 'land_delegate_view_form').id)


# 地政畫面不可出現的字樣
FORBIDDEN = re.compile(r'opportunit|\btasks?\b|\bprojects?\b|商機|任務|專案|潛在客戶|下次面試', re.I)
CJK = re.compile('[\u4e00-\u9fff]')


@tagged('post_install', '-at_install')
class TestLandWording(TransactionCase):
    """本模組的每一個視圖、動作、選單，英文與中文都查。自動列出，之後新增的畫面也會查到。

    和網頁一樣只給視圖編號與語言，不帶 land_ui；看的是欄位標籤、提示、選項、按鈕、內文，
    以及自訂篩選、分組選單列得到的欄位。
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.boss = new_test_user(
            cls.env, 'wording_boss', groups=L + 'group_land_manager', email='wording_boss@example.com')

    def _own(self, model):
        data = self.env['ir.model.data'].search([('module', '=', L[:-1]), ('model', '=', model)])
        return self.env[model].browse(data.mapped('res_id')).exists()

    def _terms(self, env, views, view_type):
        """[(位置, 文字)]。views：一次載入的 [(編號, 類型)]；只看 view_type 那一個。"""
        view = env['ir.ui.view'].sudo().browse(dict((kind, view_id) for view_id, kind in views)[view_type])
        result = env[view.model].get_views(views)
        info = {model: data['fields'] for model, data in result['models'].items()}
        terms = []

        def add(where, text):
            if text and str(text).strip():
                terms.append((where, str(text).strip()))

        def walk(node, model):
            if not isinstance(node.tag, str) or {'1', 'True'} & {node.get('invisible'), node.get('column_invisible')}:
                return
            if node.tag == 'field' and node.getparent().tag == 'kanban':
                return  # 只是載入資料
            name = node.get('name') or node.tag
            for attribute in ('string', 'help', 'placeholder', 'title', 'confirm', 'aria-label', 'sum'):
                add('%s/%s' % (name, attribute), node.get(attribute))
            add(name, node.text)
            for child in node:
                add(name, child.tail)
            field = info.get(model, {}).get(name) if node.tag == 'field' else None
            if field:
                if not node.get('string') and not node.get('nolabel') and view_type != 'kanban':
                    add(name + '/label', field['string'])
                if not node.get('help') and view_type != 'search':
                    add(name + '/tooltip', field.get('help'))
                for _value, label in field.get('selection') or []:
                    add(name + '/option', label)
                model = field.get('relation') or model
            for child in node:
                walk(child, model)

        walk(etree.fromstring(result['views'][view_type]['arch']), view.model)
        if view_type == 'search':
            for name, field in info[view.model].items():
                if field.get('searchable') or field.get('groupable'):
                    add(name + '/custom filter', field['string'])
        return terms

    def _all_terms(self, lang):
        env = self.env(user=self.boss, context={'lang': lang})
        terms = {}
        for action in self._own('ir.actions.act_window'):
            values = env['ir.actions.act_window']._for_xml_id(action.get_external_id()[action.id])
            terms['action %s' % action.id] = [('name', values['name']), ('help', re.sub('<[^>]+>', ' ', values['help'] or ''))]
            # 動作一次載入所有視圖，搜尋視圖的自訂篩選取決於這一組
            views = [(view_id, kind) for view_id, kind in values['views'] if view_id]
            if values['search_view_id']:
                terms['%s search' % values['name']] = self._terms(
                    env, views + [(values['search_view_id'][0], 'search')], 'search')
        for view in self._own('ir.ui.view').filtered(lambda v: v.mode == 'primary' and v.type != 'qweb'):
            terms[view.name] = [term for term in self._terms(env, [(view.id, view.type)], view.type)
                                if '/custom filter' not in term[0]]
        menus = env['ir.ui.menu'].browse(self._own('ir.ui.menu').ids)
        terms['menus'] = [(str(menu.id), menu.name) for menu in menus]
        return terms

    def _check(self, lang):
        terms = self._all_terms(lang)
        self.assertGreater(len(terms), 30, '前提：真的有列出本模組的視圖')
        bad = [(view, *term) for view, rows in terms.items() for term in rows if FORBIDDEN.search(term[1])]
        self.assertFalse(bad)
        return terms

    def test_english(self):
        self._check('en_US')

    def test_chinese(self):
        if 'zh_TW' not in dict(self.env['res.lang'].get_installed()):
            self.skipTest('zh_TW is not installed')
        terms = self._check('zh_TW')
        # 自己的畫面不可留下沒翻譯的英文；Email、LINE 這類專有名詞除外
        # 「完整設定」是原生表單的內容，原生模組自己沒翻譯的不算
        missing = {term for view, rows in terms.items() if not str(view).endswith('.settings') for where, term in rows
                   if '/custom filter' not in where and re.search('[A-Za-z]{2}', term) and not CJK.search(term)}
        self.assertFalse(missing - {'Email', 'LINE'})

    def test_check_can_fail(self):
        """反向：關掉用語替換，同一個設定頁就會被抓到。"""
        for xmlid in ('project.res_config_settings_view_form', 'crm.res_config_settings_view_form'):
            view = self.env.ref(xmlid)
            # 系統設定只有系統管理員能讀，地政管理者不行
            env = self.env(user=self.env.ref('base.user_admin'), context={'lang': 'en_US'})
            self.assertFalse(
                [term for _where, term in self._terms(env, [(view.id, view.type)], view.type) if FORBIDDEN.search(term)], xmlid)
            with without_land_terms(self.env):
                terms = self._terms(env, [(view.id, view.type)], view.type)
                self.assertTrue([term for _where, term in terms if FORBIDDEN.search(term)], xmlid)
        # 原生的專案、商機、任務表單已經換成地政的，查不到
        for xmlid in ('project.edit_project', 'crm.crm_lead_view_form', 'project.view_task_form2'):
            view = self.env.ref(xmlid)
            terms = self._terms(self.env(user=self.boss, context={'lang': 'en_US'}), [(view.id, view.type)], view.type)
            self.assertTrue(terms)
            self.assertFalse([term for _where, term in terms if FORBIDDEN.search(term)], xmlid)
