# -*- coding: utf-8 -*-
import re

from lxml import etree
from markupsafe import Markup

from odoo.service import model as service_model
from odoo.tests.common import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import translate

from odoo.addons.dobtor_land_administration_agent.models import land_terms
from odoo.addons.dobtor_land_administration_agent.models.land_terms import replace

MODULE = 'dobtor_land_administration_agent.'
# 換完之後不可再出現的字。佔位符、網址、程式識別字先拿掉再查
LEFT = re.compile(
    r'專案|任務|商機|潛在客戶|線索|銷售漏斗|銷售機會|'
    r'\b(?:projects?|(?:sub-?)?tasks?|opportunit(?:y|ies)|pipelines?)\b', re.I | re.A)
PROTECTED = re.compile(land_terms.PROTECTED, re.A)


def left(text):
    return bool(text) and bool(LEFT.search(PROTECTED.sub(' ', str(text))))


@tagged('post_install', '-at_install')
class TestReplace(TransactionCase):
    """純函式：對照表與不可動的部分。"""

    def test_chinese(self):
        for source, expected in (
                ('專案經理', '承辦地政士'), ('專案', '案件'), ('專案任務', '案件步驟'), ('子任務', '子步驟'),
                ('相關任務與專案', '相關步驟與案件'), ('專案類型', '案由'), ('我的商機漏斗', '我的諮詢'),
                ('潛在商機/商機', '諮詢'), ('潛在客戶', '諮詢'), ('專案項目', '案件')):
            self.assertEqual(replace(source, 'zh_TW'), expected)

    def test_english(self):
        for source, expected in (
                ('Project Manager', 'Land Agent in Charge'), ('All Projects', 'All Cases'), ('a task', 'a step'),
                ('TASKS', 'STEPS'), ('Sub-tasks', 'Sub-steps'), ('Lead/Opportunity', 'Consultation'),
                ('Create an opportunity', 'Create a consultation'), ('My Pipeline', 'My Consultations'),
                ('Projected revenue', 'Projected revenue'), ('This leads to errors', 'This leads to errors'),
                ('Lead Time', 'Lead Time')):
            self.assertEqual(replace(source, 'en_US'), expected)

    def test_second_pass_changes_nothing(self):
        for term in [*land_terms.ZH, *land_terms.EN]:
            once = replace(term)
            self.assertEqual(replace(once), once, term)
            self.assertFalse(left(once), term)

    def test_markup_and_placeholders_are_kept(self):
        for source, expected in (
                ('專案 %(project)s 的任務 %s', '案件 %(project)s 的步驟 %s'),
                ('Task {task_name} on %(project)s', 'Step {task_name} on %(project)s'),
                ('<i class="fa fa-tasks" title="任務"/> 任務', '<i class="fa fa-tasks" title="步驟"/> 步驟'),
                ('<a href="/odoo/project/task">Task</a>', '<a href="/odoo/project/task">Step</a>'),
                ('see https://x.tw/project/task', 'see https://x.tw/project/task'),
                ('project.task', 'project.task')):
            self.assertEqual(replace(source), expected)
        self.assertIsInstance(replace(Markup('<b>Task</b>')), Markup)

    def test_other_languages_and_empty(self):
        self.assertEqual(replace('Le Project', 'fr_FR'), 'Le Project')
        for value in (False, None, '', 5):
            self.assertEqual(replace(value), value)


@tagged('post_install', '-at_install')
class TestTermsOutput(TransactionCase):
    """各個輸出點。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['res.lang']._activate_lang('zh_TW')
        cls.user = new_test_user(
            cls.env, login='terms_user', email='terms_user@example.com', lang='zh_TW',
            groups='base.group_user,project.group_project_manager,sales_team.group_sale_manager,base.group_no_one,base.group_allow_export')
        cls.uenv = cls.env(user=cls.user, context={'lang': 'zh_TW'})

    # ---------------- 使用者的資料 ----------------
    def test_user_data_is_never_changed(self):
        """專案名稱就叫「任務管理專案」：讀取、顯示名稱、分組、匯出、訊息都原樣。"""
        name = '任務管理專案'
        project = self.env['project.project'].create({'name': name})
        task = self.env['project.task'].create({'name': '商機盤點任務', 'project_id': project.id})
        project, task = project.with_env(self.uenv), task.with_env(self.uenv)
        self.assertEqual(project.read(['name', 'display_name'])[0]['name'], name)
        self.assertEqual(project.display_name, name)
        self.assertEqual(task.web_read({'name': {}, 'project_id': {'fields': {'display_name': {}}}})[0],
                         {'id': task.id, 'name': '商機盤點任務', 'project_id': {'id': project.id, 'display_name': name}})
        groups = task.web_read_group([('id', '=', task.id)], ['__count'], ['project_id'])['groups']
        self.assertEqual(groups[0]['project_id'][1], name)
        self.assertEqual(task.export_data(['name', 'project_id'])['datas'], [['商機盤點任務', name]])
        task.message_post(body='這個專案的任務')
        self.assertIn('這個專案的任務', task.message_ids[0].body)
        # 帶著名稱的系統訊息：只換固定的文字，不換套進去的名稱
        message = self.uenv._('Project: %(name)s', name=name)
        self.assertIn(name, message)
        wizard = self.uenv['project.task'].get_views([(False, 'form')])
        self.assertNotIn(name, wizard['views']['form']['arch'])

    def test_export_labels_match_import(self):
        """匯出的技術名稱不變；用標題匯出的檔案，匯入時認的也是同一組標題。"""
        fields_info = self.uenv['project.task'].fields_get(['project_id', 'user_ids'])
        self.assertIn('project_id', fields_info)
        self.assertEqual(fields_info['project_id']['string'], '案件')
        tree = self.uenv['base_import.import'].get_fields_tree('project.task')
        self.assertIn(('project_id', '案件'), [(field['name'], field['string']) for field in tree])

    # ---------------- 輸出點 ----------------
    def test_server_messages(self):
        self.assertEqual(self.uenv['project.task'].env._('%(name)s', name='專案'), '專案')
        module, lang = 'project', 'zh_TW'
        source = 'Private task cannot be converted into sub-task. Please set a project on the task to gain access to this feature.'
        native = translate.code_translations.get_python_translations(module, lang).get(source)
        if native:  # 原文改版時不強求
            self.assertTrue(left(native))
            self.assertFalse(left(translate.get_translation(module, lang, source, ())))
        self.assertEqual(
            translate.get_translation('base', 'en_US', 'Task %s of %s', ('Task Force', 'Project X')),
            'Step Task Force of Project X')
        self.assertEqual(
            translate.get_translation('base', 'en_US', 'Task %s', (Markup('<b>Task</b>'),)), Markup('Step <b>Task</b>'))
        lazy = translate.LazyGettext('Task', _module='base')
        self.assertEqual(lazy._translate('en_US'), 'Step')

    def test_other_databases_are_not_affected(self):
        """同一個服務的其他資料庫沒有裝本模組，_() 要維持原樣。"""
        native = land_terms._is_installed
        self.addCleanup(setattr, land_terms, '_is_installed', native)
        land_terms._is_installed = lambda: False
        self.assertEqual(translate.get_translation('base', 'en_US', 'Task %s', ('A',)), 'Task A')

    def test_constraint_message(self):
        self.env.cr.execute(
            "SELECT name FROM ir_model_constraint WHERE type = 'u' AND message->>'en_US' LIKE '%project%'")
        keys = [key for key, in self.env.cr.fetchall()]
        self.assertTrue(keys)
        for key in keys:
            for lang in ('zh_TW', 'en_US'):
                message = service_model.translate_sql_constraint(self.env.cr, key, lang)
                self.assertFalse(left(message), message)

    def test_settings_and_technical_models_are_excluded(self):
        settings = self.env['res.config.settings'].with_context(lang='en_US')
        arch = settings.get_view(self.env.ref('base.res_config_settings_view_form').id, 'form')['arch']
        self.assertIn('Project', arch)
        self.assertTrue(land_terms.EXCLUDED_MODELS.match('ir.model'))
        self.assertFalse(land_terms.EXCLUDED_MODELS.match('project.task'))
        self.assertFalse(land_terms.EXCLUDED_MODELS.match('base_import.import'))

    def test_chatter(self):
        project = self.uenv['project.project'].create({'name': '任務管理專案', 'privacy_visibility': 'employees'})
        self.assertFalse(left(project.message_ids[-1:].body), project.message_ids[-1:].body)
        self.assertFalse(left(self.uenv['ir.model'].display_name_for(['project.project'])[0]['display_name']))

    def _arch_terms(self, arch):
        for node in etree.fromstring(arch).iter():
            if isinstance(node.tag, str):
                yield from (node.get(name) for name in land_terms.ARCH_ATTRIBUTES)
                if node.get('invisible') not in ('1', 'True'):
                    yield from (node.text, node.tail)

    def test_every_view_field_menu_and_action(self):
        """裝在這個資料庫的所有畫面：視圖、欄位、選單、動作，中英文都查。"""
        views = self.env['ir.ui.view'].search([
            ('type', 'in', ('form', 'list', 'kanban', 'search', 'calendar', 'pivot', 'graph', 'activity')),
            '|', ('mode', '=', 'primary'), ('inherit_id', '=', False), ('model', '!=', False)])
        found, checked = set(), 0
        for lang in ('zh_TW', 'en_US'):
            env = self.env(context={'lang': lang})
            for view in views:
                if view.model not in env or land_terms.EXCLUDED_MODELS.match(view.model):
                    continue
                checked += 1
                for term in self._arch_terms(env[view.model].get_view(view.id, view.type)['arch']):
                    if left(term):
                        found.add((lang, view.xml_id, term.strip()[:80]))
            for name in env.registry.models:
                if land_terms.EXCLUDED_MODELS.match(name) or env[name]._abstract:
                    continue
                for field, info in env[name].fields_get(attributes=['string', 'help', 'selection']).items():
                    if name == 'res.users' and field.startswith(('in_group_', 'sel_groups_')):
                        continue  # 權限設定：群組名稱與原廠文件一致
                    labels = [info.get('string'), info.get('help'), *[label for _v, label in info.get('selection') or ()]]
                    if any(left(label) for label in labels):
                        found.add((lang, name, field))
            for menu in env['ir.ui.menu'].load_menus(False).values():
                if left(menu['name']):
                    found.add((lang, 'menu', menu['name']))
            for action in env['ir.actions.act_window'].search([('res_model', 'not like', 'ir.%')]):
                values = action._get_action_dict()
                if left(values['name']) or left(values.get('help')):
                    found.add((lang, 'action', values['name']))
        self.assertGreater(checked, 200)
        self.assertFalse(found, '\n'.join(map(str, sorted(found, key=str)[:60])))


@tagged('post_install', '-at_install')
class TestTermsSession(HttpCase):

    def test_session_carries_the_same_table(self):
        new_test_user(self.env, login='terms_http', password='terms_http', groups='base.group_user')
        self.authenticate('terms_http', 'terms_http')
        info = self.make_jsonrpc_request('/web/session/get_session_info', {})
        self.assertEqual(info['land_terms']['zh'], land_terms.ZH)
        self.assertEqual(info['land_terms']['pattern'], land_terms.PATTERN)
