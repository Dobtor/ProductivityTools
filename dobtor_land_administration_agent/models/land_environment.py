# -*- coding: utf-8 -*-
"""裝了地政模組的資料庫只有一套環境：原本的 CRM、專案、待辦應用程式保留位置，內容換成地政的。

三張對照表，全部在「載入時」替換，不改寫任何原生記錄。所以原生模組升級、重新載入譯文不會蓋掉地政的
內容，卸載本模組後也自然恢復：

- MENUS：選單的名稱、順序、上層、收起哪些（ir.ui.menu.load_menus 的結果）
- ACTIONS：原生動作 → 地政動作（ir.actions.act_window._get_action_dict 的結果）。原生動作的編號、網址、
  domain 保留，書籤、儲存的篩選、智慧按鈕帶的條件都照舊
- VIEWS：沒有指定視圖，或明確指定原生主畫面時，改用地政視圖（get_view）。其他模組會直接指定原生視圖，
  網頁端載入視圖時也不送 context，所以要在這裡換

只套用在內部使用者；入口網站使用者看到的畫面不變。介面文字的替換在 land_terms.py。
"""
import ast
import copy

from lxml import etree

from odoo import api, models, tools
from odoo.tools import LazyTranslate

_lt = LazyTranslate(__name__)

MODULE = 'dobtor_land_administration_agent'
NATIVE = 'dobtor_mail_activity_project'

# xmlid → name（換名稱）、sequence、parent（換上層）、hide（收起，連同下層）、
# flatten（收起這一層，其餘下層往上移；其他模組也可能把選單掛在這裡）
MENUS = {
    # ---- CRM → 諮詢
    'crm.crm_menu_root': {'name': _lt('Consultations')},
    'crm.menu_crm_opportunities': {'name': _lt('Consultations'), 'parent': 'crm.crm_menu_root', 'sequence': 1},
    'sale_crm.sale_order_menu_quotations_crm': {'parent': 'crm.crm_menu_root', 'sequence': 2},
    'crm.res_partner_menu_customer': {'parent': 'crm.crm_menu_root', 'sequence': 3},
    'crm.crm_menu_sales': {'flatten': True},
    'crm.crm_lead_menu_my_activities': {'hide': True},  # 改看每週待辦
    'crm.sales_team_menu_team_pipeline': {'hide': True},  # 設定裡有銷售團隊
    'crm.crm_menu_leads': {'hide': True},
    'crm.menu_import_crm': {'hide': True},
    'crm.crm_menu_forecast': {'hide': True},
    'crm.crm_opportunity_report_menu': {'name': _lt('Consultation Analysis')},
    'crm.crm_opportunity_report_menu_lead': {'hide': True},
    'crm.crm_activity_report_menu': {'hide': True},
    'crm.menu_crm_config_opportunity': {'hide': True},
    'crm.menu_crm_config_lead': {'name': _lt('Consultations')},
    'crm.menu_crm_lead_stage_act': {'hide': True},  # 原生只在開發者模式出現，本模組另外提供
    'crm.menu_crm_lost_reason': {'name': _lt('Reasons for Not Engaging')},
    'crm_iap_mine.crm_menu_lead_generation': {'hide': True},
    'crm.crm_recurring_plan_menu_config': {'hide': True},
    # ---- 專案 → 案件
    'project.menu_main_pm': {'name': _lt('Cases')},
    'project.menu_projects': {'name': _lt('Cases')},
    'project.menu_projects_group_stage': {'name': _lt('Cases')},
    'project.menu_project_management': {'name': _lt('Steps')},
    'project.menu_project_management_my_tasks': {'name': _lt('My Steps')},
    'project.menu_project_management_all_tasks': {'name': _lt('All Steps')},
    'project.menu_project_report_task_analysis': {'name': _lt('Step Analysis')},
    'project.menu_projects_config': {'hide': True},  # 和「案件」是同一份清單
    'project.menu_projects_config_group_stage': {'hide': True},
    'project.menu_project_config_project_stage': {'name': _lt('Case Stages'), 'sequence': 5},
    'project.menu_project_config_project': {'hide': True},  # 同上，本模組另外提供
    'project.mail_activity_plan_menu_config_project': {'hide': True},  # 和交辦範本是同一份資料
    NATIVE + '.menu_project_template': {'name': _lt('Step Templates'), 'sequence': 1},
    NATIVE + '.menu_activity_plan_step': {'name': _lt('To-do Templates'), 'sequence': 2},
    NATIVE + '.menu_dobtor_project_type_category': {'name': _lt('Case Categories'), 'sequence': 3},
    NATIVE + '.menu_dobtor_project_type': {'name': _lt('Case Types'), 'sequence': 3},
    NATIVE + '.menu_project_party_role': {'name': _lt('Party Roles'), 'sequence': 4},
    # ---- 儀表板：原生沒有中文譯名
    'spreadsheet_dashboard.spreadsheet_dashboard_menu_root': {'name': _lt('Dashboards')},
    'spreadsheet_dashboard.spreadsheet_dashboard_menu_dashboard': {'name': _lt('Dashboards')},
    'spreadsheet_dashboard.spreadsheet_dashboard_menu_configuration_dashboards': {'name': _lt('Dashboards')},
    # ---- 工時表
    'hr_timesheet.timesheet_menu_report_timesheet_by_project': {'name': _lt('By Case')},
    'hr_timesheet.timesheet_menu_report_timesheet_by_task': {'name': _lt('By Step')},
}

# 原生動作 → 地政動作。地政動作不可以同時是原生動作（test_environment 檢查），所以不會一直換下去
ACTIONS = {
    'crm.crm_lead_action_pipeline': 'consult_action',
    'crm.crm_lead_opportunities': 'consult_action',
    'crm.crm_lead_all_leads': 'consult_action',
    'crm.crm_case_form_view_salesteams_opportunity': 'consult_action',
    'crm.crm_case_form_view_salesteams_lead': 'consult_action',
    'project.open_view_project_all': 'case_action',
    'project.open_view_project_all_group_stage': 'case_action',
    'project.open_view_project_all_config': 'case_action',
    'project.open_view_project_all_config_group_stage': 'case_action',
    'project.action_view_task': 'step_action_all',
    'project.action_view_all_task': 'step_action_all',
    'project.action_view_my_task': 'step_action_my',
    NATIVE + '.dobtor_project_type_action': 'case_type_action',
    NATIVE + '.action_project_template': 'step_template_action',
    NATIVE + '.action_activity_plan_step': 'todo_template_action',
    NATIVE + '.project_party_role_action': 'party_role_action',
    'dobtor_mail_activity.action_mail_activity_my_schedule': 'action_land_todo',
}
# domain 也用地政的：內部專案不是案件，它的步驟不列在「所有步驟」，和案件清單一致
LAND_DOMAIN = {'project.action_view_all_task'}
# 原生沒有 domain 的動作補上：分析也不含內部專案
ACTION_DOMAINS = {'project.action_project_task_user_tree': "[('project_id.is_internal_project', '=', False)]"}
# 只換名稱：畫面本身沿用原生的
ACTION_NAMES = {
    'crm.crm_opportunity_report_action': _lt('Consultation Analysis'),
    'project.action_project_task_user_tree': _lt('Step Analysis'),
    'project.project_project_stage_configure': _lt('Case Stages'),
    'crm.crm_stage_action': _lt('Consultation Stages'),
    'crm.crm_lost_reason_action': _lt('Reasons for Not Engaging'),
    'crm.crm_lead_lost_action': _lt('Not Engaged'),
    NATIVE + '.dobtor_project_type_category_action': _lt('Case Categories'),
}

# {模型: {視圖類型: (地政視圖, 預設也用它嗎, [也要換掉的原生視圖])}}
VIEWS = {
    'crm.lead': {
        'form': ('consult_view_form', True, ['crm.crm_lead_view_form']),
        'list': ('consult_view_list', True, ['crm.crm_case_tree_view_oppor', 'crm.crm_case_tree_view_leads']),
        'kanban': ('consult_view_kanban', True, ['crm.crm_case_kanban_view_leads', 'crm.view_crm_lead_kanban']),
        'search': ('consult_view_search', True, []),
    },
    'crm.lead.lost': {'form': ('consult_lost_view_form', True, ['crm.crm_lead_lost_view_form'])},
    'project.project': {
        'form': ('case_view_form', True, ['project.edit_project']),
        'list': ('case_view_list', True, [
            'project.view_project', 'project.project_list_view_group_stage',
            'project.view_project_config', 'project.view_project_config_group_stage']),
        'kanban': ('case_view_kanban', True, [
            'project.view_project_kanban', 'project.project_kanban_view_group_stage',
            'project.view_project_config_kanban', 'project.view_project_config_kanban_group_stage']),
        'search': ('case_view_search', True, []),
    },
    'project.task': {
        'form': ('step_view_form', True, ['project.view_task_form2', 'project.view_task_form_res_partner']),
        'list': ('step_view_list_all', True, [
            'project.view_task_tree2', 'project.open_view_my_tasks_list_view', 'project.open_view_all_tasks_list_view']),
        'kanban': ('step_view_kanban_all', True, [
            'project.view_task_kanban', 'project.view_task_kanban_inherit_my_task',
            'project.view_task_kanban_inherit_all_task', 'project.view_task_kanban_res_partner',
            'project.view_task_kanban_inherit_view_default_project']),
        'search': ('step_view_search', True, []),
    },
    'project.party': {
        'list': ('party_view_list', True, []),
        'kanban': ('party_view_kanban', True, []),
        'search': ('party_view_search', True, []),
    },
    'dobtor.project.type.category': {
        'list': ('case_category_view_list', True, [NATIVE + '.dobtor_project_type_category_view_list']),
    },
    'dobtor.project.type': {
        'list': ('case_type_view_list', True, [NATIVE + '.dobtor_project_type_view_list']),
        'search': ('case_type_view_search', True, []),
    },
    'dobtor.project.template': {
        'form': ('step_template_view_form', True, [NATIVE + '.project_template_view_form']),
        'list': ('step_template_view_list', True, [NATIVE + '.project_template_view_list']),
        'search': ('step_template_view_search', True, []),
    },
    'dobtor.project.template.apply': {
        'form': ('case_template_apply_view_form', True, [NATIVE + '.project_template_apply_view_form']),
    },
    # 活動計畫也用在別的單據上，所以只換明確指定的，不當預設
    'mail.activity.plan': {
        'form': ('todo_template_view_form', False, [NATIVE + '.activity_plan_view_form_step']),
        'list': ('todo_template_view_list', False, [NATIVE + '.activity_plan_view_list_step']),
    },
    # 待辦：從選單、智慧按鈕、聊天區或彈窗開，都是同一張表單與卡片；待辦總覽等清單各有自己的欄位，不當預設
    'mail.activity': {
        'form': ('land_todo_view_form', True, [
            'dobtor_mail_activity.mail_activity_view_form_schedule',
            'dobtor_mail_activity.mail_activity_view_form_unassigned']),
        'kanban': ('land_todo_view_kanban', False, [
            'dobtor_mail_activity.mail_activity_view_kanban_schedule',
            'dobtor_mail_activity.mail_activity_view_kanban_compact']),
        'list': ('land_todo_view_list', False, ['dobtor_mail_activity.mail_activity_view_list_schedule']),
    },
}


def is_land(env):
    """這個使用者看的是不是地政環境：所有內部使用者都是，入口網站與公開使用者不是。"""
    return env.user._is_internal()


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def load_menus(self, debug):
        menus = super().load_menus(debug)
        # 上層的結果有快取，要改的是複本
        return self._land_menus(copy.deepcopy(menus)) if is_land(self.env) else menus

    @api.model
    def load_menus_root(self):
        root = super().load_menus_root()
        if is_land(self.env):
            root = copy.deepcopy(root)
            for menu in root['children']:
                rule = MENUS.get(menu['xmlid'], {})
                if rule.get('name'):
                    menu['name'] = self.env._(rule['name'])
        return root

    @api.model
    def _land_menus(self, menus):
        ids = {menu['xmlid']: menu_id for menu_id, menu in menus.items() if menu.get('xmlid')}
        rules = {ids[xmlid]: rule for xmlid, rule in MENUS.items() if xmlid in ids}

        def detach(menu_id):
            for menu in menus.values():
                if menu_id in menu['children']:
                    menu['children'].remove(menu_id)

        def drop(menu_id):
            for child_id in menus.pop(menu_id)['children']:
                drop(child_id)

        for menu_id, rule in rules.items():
            menu = menus[menu_id]
            if rule.get('name'):
                menu['name'] = self.env._(rule['name'])
            if 'sequence' in rule:
                menu['sequence'] = rule['sequence']
            parent_id = ids.get(rule.get('parent'))
            if parent_id:
                detach(menu_id)
                menus[parent_id]['children'].append(menu_id)
                menu['parent_id'] = [parent_id, menus[parent_id]['name']]
        # 搬完才收，否則會連同要搬走的一起收掉
        for menu_id, rule in rules.items():
            if rule.get('hide') and menu_id in menus:
                detach(menu_id)
                drop(menu_id)
        for menu_id, rule in rules.items():
            if rule.get('flatten') and menu_id in menus:
                parent_id = next(key for key, menu in menus.items() if menu_id in menu['children'])
                detach(menu_id)
                for child_id in menus.pop(menu_id)['children']:
                    menus[parent_id]['children'].append(child_id)
                    menus[child_id]['parent_id'] = [parent_id, menus[parent_id]['name']]
        # 收完後沒有下層也沒有動作的資料夾，點了不會有反應
        empty = True
        while empty:
            empty = [menu_id for menu_id, menu in menus.items()
                     if menu['id'] and menu_id in rules and not menu['children'] and not menu.get('action')]
            for menu_id in empty:
                detach(menu_id)
                drop(menu_id)
        for menu in menus.values():
            menu['children'].sort(key=lambda child_id: menus[child_id]['sequence'])
        return menus


class IrActionsActWindow(models.Model):
    _inherit = 'ir.actions.act_window'

    @api.model
    @tools.ormcache()
    def _land_actions(self):
        """{原生動作編號: (地政動作編號, 地政搜尋視圖裡的篩選與欄位名稱, domain 用地政的嗎)}；沒安裝的模組略過。"""
        result = {}
        for xmlid, land in ACTIONS.items():
            native = self.env.ref(xmlid, raise_if_not_found=False)
            land = self.env.ref('%s.%s' % (MODULE, land), raise_if_not_found=False)
            if native and land:
                search = land.sudo().search_view_id
                names = etree.fromstring(search.get_combined_arch()).xpath('//filter/@name | //field/@name') if search else []
                result[native.id] = (land.id, frozenset(map(str, names)), xmlid in LAND_DOMAIN)
        return result

    @api.model
    @tools.ormcache()
    def _land_action_names(self):
        actions = {xmlid: self.env.ref(xmlid, raise_if_not_found=False) for xmlid in ACTION_NAMES}
        return {action.id: xmlid for xmlid, action in actions.items() if action}

    def _get_action_dict(self):
        """所有開啟方式（選單、智慧按鈕、書籤、網址、重新整理）都經過這裡，包括程式裡的 _for_xml_id。"""
        result = super()._get_action_dict()
        if not is_land(self.env):
            return result
        if self.id in self._land_action_names():
            xmlid = self._land_action_names()[self.id]
            result['name'] = result['display_name'] = self.env._(ACTION_NAMES[xmlid])
            if xmlid in ACTION_DOMAINS and not result['domain']:
                result['domain'] = ACTION_DOMAINS[xmlid]
        replacement = self._land_actions().get(self.id)
        if not replacement:
            return result
        land_id, search_names, land_domain = replacement
        land = self.browse(land_id)._get_action_dict()
        for key in ('name', 'display_name', 'help', 'view_mode', 'mobile_view_mode', 'views', 'view_id',
                    'search_view_id', 'limit'):
            result[key] = land[key]
        # 編號、網址、內嵌動作留原生的。domain 以原生為準，原生沒有或列在 LAND_DOMAIN 才用地政的
        if land_domain or not result['domain'] or not result['domain'].strip() or result['domain'].strip() == '[]':
            result['domain'] = land['domain']
        result['context'] = self._land_merge_context(result['context'], land['context'], search_names)
        return result

    @api.model
    def _land_merge_context(self, native, land, search_names):
        """合併兩段 context 原始碼（裡面可能有 uid、active_id，不可先計算），地政的優先。

        原生的預設篩選只有在地政搜尋視圖也有同名的才留下，例如「這個客戶的諮詢」；其餘的沒有作用。
        """
        try:
            trees = [ast.parse((source or '{}').strip(), mode='eval').body for source in (native, land)]
        except SyntaxError:
            return land  # 使用者自訂的動作可能寫壞；地政的 context 一定是對的
        if not all(isinstance(tree, ast.Dict) and all(isinstance(key, ast.Constant) for key in tree.keys) for tree in trees):
            return land
        merged = {}
        for tree in trees:
            for key, value in zip(tree.keys, tree.values):
                merged[key.value] = value
        prefix = 'search_default_'
        merged = {key: value for key, value in merged.items()
                  if not key.startswith(prefix) or key[len(prefix):] in search_names}
        return ast.unparse(ast.Dict(keys=[ast.Constant(key) for key in merged], values=list(merged.values())))


class Base(models.AbstractModel):
    _inherit = 'base'

    @api.model
    @tools.ormcache('self._name')
    def _land_views(self):
        """{視圖類型: (地政視圖編號, 預設也用它嗎, 要換掉的原生視圖編號)}"""
        result = {}
        for view_type, (land, default, natives) in VIEWS.get(self._name, {}).items():
            view = self.env.ref('%s.%s' % (MODULE, land), raise_if_not_found=False)
            if view:
                natives = [self.env.ref(xmlid, raise_if_not_found=False) for xmlid in natives]
                result[view_type] = (view.id, default, frozenset(native.id for native in natives if native))
        return result

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        # 在視圖快取之前換，快取的鍵才會是地政視圖的編號
        if self._name in VIEWS and is_land(self.env):
            land_id, default, natives = self._land_views().get(view_type, (False, False, ()))
            requested = view_id
            if not requested:
                reference = self.env.context.get(view_type + '_view_ref')
                if isinstance(reference, str) and '.' in reference:
                    requested = self.env['ir.model.data']._xmlid_to_res_id(reference, raise_if_not_found=False)
            if land_id and (requested in natives if requested else default):
                view_id = land_id
        return super().get_view(view_id, view_type, **options)


class CrmTeam(models.Model):
    _inherit = 'crm.team'

    @api.model
    def _action_update_to_pipeline(self, action):
        """沒有加入團隊的人，原生會把空白說明換成「建立商機、請先加入團隊」。"""
        help_text = action.get('help')
        action = super()._action_update_to_pipeline(action)
        if is_land(self.env):
            action['help'] = help_text
        return action
