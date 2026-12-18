# -*- coding: utf-8 -*-
"""Industry template, project part (decision 66): project stages as a life cycle, task stages
used as work types, one activity plan per task stage, and the task's "Apply Activity Plan" button."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

# 生命週期：(名稱, 對應的原生階段, 順序, 收合)。有原生階段的就沿用（待辦事項＝待啟動、進行中＝執行中、
# 完成＝已結案、已取消＝取消），只新增「驗收中」「維運交接」，排在進行中與完成之間
SOFTWARE_PROJECT_STAGES = [
    ('待啟動', 'project.project_project_stage_0', 10, False),
    ('執行中', 'project.project_project_stage_1', 15, False),
    ('驗收中', None, 17, False),
    ('維運交接', None, 18, False),
    ('已結案', 'project.project_project_stage_2', 20, True),
    ('取消', 'project.project_project_stage_3', 25, True),
]
SOFTWARE_TEMPLATE_PROJECT = '軟體導入專案範本'

# 任務階段（＝類型）與各自的活動計畫：(安排動作, 摘要, 開始日之後幾天)
TODO, EMAIL, MEETING, UPLOAD = ('mail.mail_activity_data_todo', 'mail.mail_activity_data_email',
                                'mail.mail_activity_data_meeting', 'mail.mail_activity_data_upload_document')
SOFTWARE_TASK_STAGES = [
    ('環境建置', [(TODO, '確認環境規格', 0), (EMAIL, '向客戶索取網域與 DNS', 1),
              (TODO, '開通測試與正式環境', 3), (TODO, '建立帳號與權限', 4), (TODO, '設定備份與監控', 5)]),
    ('系統設定', [(MEETING, '現行流程訪談', 0), (TODO, '設定規劃', 2), (TODO, '公司與主檔參數設定', 5),
              (TODO, '單據格式調整', 7), (MEETING, '設定確認會議', 8), (UPLOAD, '設定確認書', 9)]),
    ('程式開發', [(TODO, '撰寫規格', 2), (MEETING, '規格確認', 3), (TODO, '開發', 10),
              (TODO, '程式審查', 12), (TODO, '部署到測試環境', 13)]),
    ('資料轉檔', [(TODO, '欄位對照', 2), (UPLOAD, '轉檔範本給客戶', 3), (TODO, '資料清理', 7),
              (TODO, '試轉', 10), (MEETING, '期初數核對', 12), (TODO, '正式轉檔', 14)]),
    ('內部測試', [(TODO, '撰寫測試案例', 3), (TODO, '整合測試', 7), (TODO, '缺陷修正', 10),
              (TODO, '回歸測試', 12), (UPLOAD, '測試報告', 13)]),
    ('教育訓練', [(TODO, '課程規劃', 2), (TODO, '製作教材和操作手冊', 5), (MEETING, '種子人員訓練', 7),
              (MEETING, '使用者訓練', 10), (MEETING, '客戶 UAT 陪測', 14)]),
    ('上線切換', [(TODO, '擬定切換計畫', 3), (MEETING, '上線前確認（Go/No-Go）', 5),
              (TODO, '凍結舊系統並做最終轉檔', 6), (TODO, '正式上線', 7), (TODO, '上線陪跑', 14)]),
    ('維運交接', [(UPLOAD, '系統交接文件', 3), (MEETING, '維運交接會議', 5), (TODO, '設定客戶的服務支援團隊', 6),
              (TODO, '啟用維運合約', 7), (TODO, '專案結案', 10)]),
]


class ProjectTaskType(models.Model):
    _inherit = 'project.task.type'

    dobtor_activity_plan_id = fields.Many2one(
        'mail.activity.plan', string='Default Activity Plan', domain="[('res_model', '=', 'project.task')]",
        help='Offered by the task\'s "Apply Activity Plan" button while the task is in this stage.')


class ProjectTask(models.Model):
    _inherit = 'project.task'

    def action_dobtor_apply_activity_plan(self):
        """打開原生「安排活動」並帶入目前階段的活動計畫（可改選）。"""
        self.ensure_one()
        plan = self.activity_plan_id or self.stage_id.dobtor_activity_plan_id
        Plan = self.env['mail.activity.plan']
        if not plan and not Plan.search_count([('res_model', '=', 'project.task')]):
            raise UserError(_('No activity plan for tasks yet. Create one in Project › Configuration › Task Plans.'))
        ctx = {'active_model': 'project.task', 'active_id': self.id, 'active_ids': self.ids, 'plan_mode': True}
        if plan:
            ctx['default_plan_id'] = plan.id
        Activity = self.env['mail.activity']
        if hasattr(Activity, '_helpdesk_scope_for_record'):
            scope = Activity._helpdesk_scope_for_record(self)
            if scope:
                ctx['default_helpdesk_scope'] = scope
        return {
            'type': 'ir.actions.act_window',
            'name': _('Apply Activity Plan'),
            'res_model': 'mail.activity.schedule',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': ctx,
        }


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _dobtor_activity_template_load(self, code):
        parts = super()._dobtor_activity_template_load(code)
        if code == 'software':
            self._dobtor_project_template_software()
            parts.append('project')
        return parts

    @api.model
    def _dobtor_project_template_software(self):
        env = self.env(su=True)
        # 1. 打開「專案階段」功能，補上生命週期階段（不改原生的階段）
        group = env.ref('project.group_project_stages', raise_if_not_found=False)
        user_group = env.ref('base.group_user')
        if group and group not in user_group.implied_ids:
            user_group.write({'implied_ids': [(4, group.id)]})
        PStage = env['project.project.stage'].with_context(active_test=False)
        for name, native, sequence, fold in SOFTWARE_PROJECT_STAGES:
            if native and env.ref(native, raise_if_not_found=False):
                continue
            if not PStage.search_count([('name', '=', name)]):
                PStage.create({'name': name, 'sequence': sequence, 'fold': fold})
        # 2. 活動計畫：每個任務階段一組
        Plan = env['mail.activity.plan'].with_context(active_test=False)
        plans = {}
        for name, steps in SOFTWARE_TASK_STAGES:
            plan = Plan.search([('name', '=', name), ('res_model', '=', 'project.task')], limit=1)
            if not plan:
                templates = []
                for seq, (type_xmlid, summary, days) in enumerate(steps, start=1):
                    atype = env.ref(type_xmlid, raise_if_not_found=False)
                    if not atype:
                        continue
                    templates.append((0, 0, {
                        'sequence': seq, 'activity_type_id': atype.id, 'summary': summary,
                        'responsible_type': 'on_demand', 'delay_count': days,
                        'delay_unit': 'days', 'delay_from': 'after_plan_date'}))
                plan = Plan.create({'name': name, 'res_model': 'project.task', 'template_ids': templates})
            plans[name] = plan
        # 3. 範本專案與八個任務階段（任務階段＝類型），階段帶預設活動計畫
        Project = env['project.project'].with_context(active_test=False)
        project = Project.search([('name', '=', SOFTWARE_TEMPLATE_PROJECT)], limit=1)
        if not project:
            project = Project.create({'name': SOFTWARE_TEMPLATE_PROJECT})
        TStage = env['project.task.type'].with_context(active_test=False)
        for seq, (name, _steps) in enumerate(SOFTWARE_TASK_STAGES, start=1):
            stage = project.type_ids.filtered(lambda s, n=name: s.name == n)[:1]
            if not stage:
                stage = TStage.create({'name': name, 'sequence': seq, 'project_ids': [(4, project.id)]})
            if not stage.dobtor_activity_plan_id:
                stage.dobtor_activity_plan_id = plans[name]
        return project
