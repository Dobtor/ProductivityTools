# -*- coding: utf-8 -*-
"""案件＝project.project。只有顯示與用語；計算與流程都在 dobtor_mail_activity_project。"""
from lxml import etree

from odoo import _, api, fields, models
from odoo.tools import LazyTranslate

from .land_environment import VIEWS, is_land

_lt = LazyTranslate(__name__)

MODULE = 'dobtor_land_administration_agent'
STEP_STAGES = ('step_stage_todo', 'step_stage_doing', 'step_stage_wait_customer', 'step_stage_wait_third', 'step_stage_done')
NATIVE_STAGES = tuple('project.project_project_stage_%d' % index for index in range(4))

# 選項的地政說法：{模型: {欄位: {值: 說法}}}
ROLES = {'manager': _lt('Land Agent in Charge'), 'assistant': _lt('Assistant')}
BASIS = {'start': _lt('Case start date'), 'prev': _lt('Previous step completed')}
LAND_SELECTIONS = {
    'project.project': {
        'waiting_for': {'internal': _lt('Our Office'), 'third_party': _lt('Authority')},
        'attention': {'unassigned': _lt('Not Assigned')},
    },
    'mail.activity.plan': {'step_role': ROLES},
    'mail.activity.plan.template': {'responsible_type': {
        'project_manager': ROLES['manager'], 'project_assistant': ROLES['assistant']}},
    'dobtor.project.template.line': {'step_role': ROLES, 'basis': BASIS},
    'dobtor.project.template.apply.line': {'basis': BASIS},
}
# 變更紀錄的欄位名稱：{模型: {欄位: 說法}}
TRACKING_LABELS = {
    'project.project': {
        'name': _lt('Case Name'), 'project_ref': _lt('Case No.'), 'project_type_id': _lt('Case Type'),
        'partner_id': _lt('Main Client'), 'user_id': _lt('Land Agent in Charge'), 'assistant_id': _lt('Assistant'),
        'stage_id': _lt('Stage'), 'date': _lt('Planned End')},
    'project.task': {
        'name': _lt('Step'), 'project_id': _lt('Case'), 'user_ids': _lt('Person in Charge'), 'stage_id': _lt('Status'),
        'milestone_id': _lt('Installment / Milestone'), 'date_deadline': _lt('Planned Completion')},
}


class Base(models.AbstractModel):
    _inherit = 'base'

    @api.model
    def get_views(self, views, options=None):
        result = super().get_views(views, options)
        if self._name in VIEWS and is_land(self.env):
            for view in result['views'].values():
                self._land_list_labels(etree.fromstring(view['arch']), self._name, result['models'])
        return result

    @api.model
    def _land_list_labels(self, node, model, models):
        """清單標題的提示用的是欄位原文，改成視圖上寫的名稱，同一欄才不會有兩種說法。"""
        for child in node.iterchildren(tag=etree.Element):
            fields_info = (models.get(model) or {}).get('fields', {})
            info = fields_info.get(child.get('name')) if child.tag == 'field' else None
            if info and node.tag == 'list' and child.get('string'):
                fields_info[child.get('name')] = dict(info, string=child.get('string'))
            self._land_list_labels(child, info and info.get('relation') or model, models)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        """選項的地政說法，例如「我方」→「本所」。一般用語的替換（專案→案件）在 land_terms.py。"""
        result = super().fields_get(allfields, attributes)
        selections = LAND_SELECTIONS.get(self._name)
        if selections and is_land(self.env):
            for name, labels in selections.items():
                if result.get(name, {}).get('selection'):
                    result[name]['selection'] = [
                        (value, self.env._(labels[value]) if value in labels else label)
                        for value, label in result[name]['selection']]
        return result


class ProjectProject(models.Model):
    _inherit = 'project.project'

    # 只有第一層任務是步驟；原生 task_ids 不含已完成的
    case_step_ids = fields.One2many(
        'project.task', 'project_id', string='Steps', domain=[('parent_id', '=', False)])
    case_todo_ids = fields.Many2many('mail.activity', string='Open To-dos', compute='_compute_case_todo_ids')
    case_stage_ids = fields.Many2many('project.project.stage', compute='_compute_case_stage_ids')
    case_has_timeline = fields.Boolean(compute='_compute_case_features')
    case_has_line = fields.Boolean(compute='_compute_case_features')
    stage_id = fields.Many2one(group_expand='_group_expand_case_stage')

    # ------------------------------------------------------------------ 計算
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_case_todo_ids(self):
        """案件與其步驟上的未完成待辦，依到期日排序；歸屬規則與下一步相同，依使用者權限查。"""
        Activity = self.env['mail.activity']
        for project in self:
            activity_ids = [row[1] for row in self.env.execute_query(project._origin._progress_activity_links())]
            project.case_todo_ids = Activity.search(
                [('id', 'in', activity_ids)] + Activity._project_todo_domain(), order='date_deadline, id')

    def _compute_case_features(self):
        """甘特圖與 LINE 不強制安裝，沒裝時對應的按鈕不出現。"""
        installed = self.env.registry._init_modules
        for project in self:
            project.case_has_timeline = 'dobtor_project' in installed
            project.case_has_line = 'dobtor_line_message' in installed

    @api.model
    def _case_hidden_stages(self):
        """原生階段若有一般專案在用會留著，但不是案件的階段。管理者替它設了追蹤狀態就視為要用。"""
        stages = self.env['project.project.stage'].sudo()
        for xmlid in NATIVE_STAGES:
            stages |= self.env.ref(xmlid, raise_if_not_found=False) or stages.browse()
        return stages.filtered(lambda stage: not stage.progress_state).sudo(False)

    @api.depends('company_id', 'stage_id')
    def _compute_case_stage_ids(self):
        hidden = self._case_hidden_stages()
        for project in self:
            stages = self.env['project.project.stage'].search([('company_id', 'in', [False, project.company_id.id])])
            project.case_stage_ids = (stages - hidden) | project.stage_id

    @api.model
    def _group_expand_case_stage(self, stages, domain):
        groups = self._read_group_expand_full(stages, domain)
        if is_land(self.env):
            groups = groups.filtered(lambda stage: stage in stages or stage not in self._case_hidden_stages())
        return groups

    # ------------------------------------------------------------------ 步驟階段
    @api.model
    def default_get(self, fields_list):
        """從案件選單新增的不預帶承辦：等主管派案，派案時才要求卷號。

        land_ui 由案件選單的動作帶入。其他模組建立的（例如銷售訂單）照原生預帶，否則建立的人可能馬上看不到。
        """
        res = super().default_get(fields_list)
        if self.env.context.get('land_ui') and not self.env.context.get('default_user_id') and 'user_id' in res:
            res['user_id'] = False
        return res

    @api.model_create_multi
    def create(self, vals_list):
        projects = super().create(vals_list)
        projects._ensure_case_step_stages()
        return projects

    def write(self, vals):
        res = super().write(vals)
        if vals.get('project_type_id'):
            self._ensure_case_step_stages()
        return res

    def _ensure_case_step_stages(self):
        """選了案由就有步驟階段，還沒套用範本也能手動加步驟、看得到在等誰。"""
        for project in self.filtered(lambda p: p.project_type_id and not p.type_ids):
            project._ensure_step_stages()

    def _get_standard_step_stages(self):
        """案件用地政的五個階段；被刪除、停用或改掉狀態時退回共用的做法。"""
        if self.project_type_id:
            stages = self.env['project.task.type']
            for name in STEP_STAGES:
                stages |= self.env.ref('%s.%s' % (MODULE, name), raise_if_not_found=False) or stages.browse()
            states = [stage.step_state for stage in stages.sudo() if stage.active]
            if sorted(filter(None, states)) == sorted(dict(stages._fields['step_state'].selection)):
                return stages
        return super()._get_standard_step_stages()

    def _creation_message(self):
        return _("Case opened")

    # ------------------------------------------------------------------ 開啟畫面
    def _is_land_case(self):
        """所有內部使用者、所有專案都用地政畫面；入口網站使用者不是。"""
        return is_land(self.env)

    def _land_view(self, name):
        return self.env.ref('%s.%s' % (MODULE, name)).id

    def _get_open_project_action(self):
        action = super()._get_open_project_action()
        if self._is_land_case():
            action.update({
                'name': _('Case'),
                'views': [(self._land_view('case_view_form'), 'form')],
                'context': {},
            })
        return action

    def action_open_all_settings(self):
        """少用的設定（計費、分析帳戶、別名、甘特圖…）留在原生表單的內容裡，由管理員從這裡進去。"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Case Settings'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self._land_view('case_view_form_settings'), 'form')],
        }

    def action_apply_project_template(self):
        action = super().action_apply_project_template()
        if self._is_land_case():
            action.update({
                'views': [(self._land_view('case_template_apply_view_form'), 'form')],
            })
        return action

    def action_save_as_template(self):
        action = super().action_save_as_template()
        if self._is_land_case():
            action.update({
                'views': [(self._land_view('step_template_view_form'), 'form')]})
        return action

    def action_view_leads(self):
        """諮詢紀錄：一筆直接開表單，多筆開清單。"""
        if not self._is_land_case():
            return super().action_view_leads()
        self.ensure_one()
        leads = self.env['crm.lead'].search([('project_id', '=', self.id)])
        if len(leads) == 1:
            return leads._get_open_lead_action()
        action = self.env['ir.actions.act_window']._for_xml_id(MODULE + '.consult_action')
        action.update({
            'view_mode': 'list,form', 'domain': [('id', 'in', leads.ids)], 'context': {'create': False},
            'views': [view for view in action['views'] if view[1] in ('list', 'form')],
        })
        return action

    def action_open_case_timeline(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('%(case)s Timeline', case=self.project_ref or self.name),
            'res_model': 'project.task',
            'view_mode': 'ganttaps,list,form',
            'views': [(self.env.ref('dobtor_project.view_task_ganttaps').id, 'ganttaps'),
                      (self._land_view('step_view_list'), 'list'), (self._land_view('step_view_form'), 'form')],
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id, 'active_id': self.id},
        }


class MailTrackingValue(models.Model):
    _inherit = 'mail.tracking.value'

    def _tracking_value_format_model(self, model):
        """案件與步驟的變更紀錄用畫面上的欄位名稱。"""
        formatted = super()._tracking_value_format_model(model)
        labels = TRACKING_LABELS.get(model)
        if labels and is_land(self.env):
            for value in formatted:
                if value['fieldName'] in labels:
                    value['changedField'] = self.env._(labels[value['fieldName']])
        return formatted


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def action_view_related_projects(self):
        """從聯絡人看到的是案件與諮詢，用關係人總表的欄位與用語。"""
        if not is_land(self.env):
            return super().action_view_related_projects()
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(MODULE + '.party_action')
        title = _("%(name)s's Related Cases", name=self.display_name)
        action.update({
            'name': title,
            'display_name': title,  # 麵包屑優先用 display_name
            'domain': self._party_domain(),
            'context': {},
        })
        return action
