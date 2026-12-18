# -*- coding: utf-8 -*-

import logging

from odoo import api, fields, models, _
from odoo.tools.translate import code_translations

_logger = logging.getLogger(__name__)


class CrmLead(models.Model):
    """CRM 商機擴展

    專案關聯與售前成本：
    - 商機的專案＝工時記錄歸屬。新商機預設帶「共用專案」：業務團隊的售前專案，
      團隊沒設就用公司預設工時專案（多個客戶共用，以工時上的「商機」欄位區分）。
    - 商機有了自己的專案（「建立專案」按鈕、或銷售訂單確認回寫），工時與進行中
      待辦自動從舊專案搬過去 → 交付專案的獲利面板含售前成本。
    - 沒成交的商機工時留在售前專案＝未成交售前成本（售前成本分析報表）。
    - 換業務團隊：共用專案跟著換成新團隊的售前專案，已記的工時不搬（那是當時團隊
      花的）。

    （原 dobtor_mail_activity_timesheet 併入；project_id 與工時開關無關，
    即便關閉工時記錄仍恆可選擇。）
    """
    _inherit = 'crm.lead'

    project_id = fields.Many2one(
        'project.project',
        string='Project',
        tracking=True,
        help='Project associated with this lead for timesheet tracking.',
    )
    project_is_shared = fields.Boolean(
        string='Shared Project',
        compute='_compute_project_is_shared',
        help='The project is a shared presales project (or the default timesheet '
             'project), not a project of this opportunity.',
    )
    task_count = fields.Integer(
        string='Task Count',
        compute='_compute_task_count',
    )
    presales_hours = fields.Float(
        string='Presales Hours',
        compute='_compute_presales_cost',
        help='Hours logged on this opportunity (its activities and timesheets).',
    )
    presales_cost = fields.Monetary(
        string='Presales Cost',
        compute='_compute_presales_cost',
        currency_field='company_currency',
        groups='dobtor_mail_activity_project.group_timesheet_cost_viewer',
        help='Cost of the time logged on this opportunity (hours × hourly cost).',
    )

    @api.depends('calendar_event_ids', 'calendar_event_ids.start')
    def _compute_meeting_display(self):
        """原生 CRM 把 Next Meeting 譯成「下次面試」；改用本模組自己的譯文，不動原生翻譯檔。"""
        super()._compute_meeting_display()
        native = code_translations.get_python_translations(
            'crm', self.env.lang or 'en_US').get('Next Meeting', 'Next Meeting')
        for lead in self:
            if lead.meeting_display_label == native:
                lead.meeting_display_label = _('Next Meeting')

    # ========== 共用專案 ==========

    @api.model
    def _shared_presales_projects(self):
        """售前專案（各業務團隊）＋公司預設工時專案：多個商機共用、不屬於任何一個商機。"""
        teams = self.env['crm.team'].sudo().with_context(active_test=False).search(
            [('presales_project_id', '!=', False)])
        companies = self.env['res.company'].sudo().search(
            [('default_timesheet_project_id', '!=', False)])
        return teams.presales_project_id | companies.default_timesheet_project_id

    def _default_presales_project(self):
        """新商機的預設專案：業務團隊的售前專案 → 公司預設工時專案。"""
        self.ensure_one()
        return (self.team_id.presales_project_id
                or (self.company_id or self.env.company).default_timesheet_project_id)

    @api.depends('project_id')
    def _compute_project_is_shared(self):
        shared = self._shared_presales_projects()
        for lead in self:
            lead.project_is_shared = bool(lead.project_id) and lead.project_id in shared

    # ========== 計算方法 ==========

    @api.depends('project_id')
    def _compute_task_count(self):
        """批次計算關聯專案的任務數量（共用專案不算：那不是這個商機的任務）"""
        shared = self._shared_presales_projects()
        project_ids = [lead.project_id.id for lead in self
                       if lead.project_id and lead.project_id not in shared]
        if project_ids:
            task_data = self.env['project.task']._read_group(
                [('project_id', 'in', project_ids)],
                ['project_id'],
                ['__count'],
            )
            mapped_count = {project.id: count for project, count in task_data}
        else:
            mapped_count = {}
        for lead in self:
            lead.task_count = mapped_count.get(lead.project_id.id, 0)

    def _compute_presales_cost(self):
        data = {}
        if self.ids:
            for lead, hours, amount in self.env['account.analytic.line'].sudo()._read_group(
                    [('lead_id', 'in', self.ids), ('project_id', '!=', False)],
                    ['lead_id'], ['unit_amount:sum', 'amount:sum']):
                data[lead.id] = (hours, -amount)
        for lead in self:
            hours, cost = data.get(lead.id, (0.0, 0.0))
            lead.presales_hours = hours
            lead.presales_cost = cost

    # ========== CRUD 覆寫 ==========

    @api.model_create_multi
    def create(self, vals_list):
        """商機（opportunity）未指定專案時帶共用專案（團隊售前專案 → 公司預設工時專案）。

        建立後才帶：team_id 可能由 crm 依業務員在 create 時才算出。
        潛在客戶（lead）不帶，lead 階段通常不需要工時追蹤。
        """
        leads = super().create(vals_list)
        for lead in leads:
            if lead.type == 'opportunity' and not lead.project_id:
                project = lead._default_presales_project()
                if project:
                    lead.with_context(skip_lead_timesheet_migration=True).project_id = project
        return leads

    def write(self, vals):
        """覆寫 write：

        1. Lead 轉 Opportunity 時補帶共用專案
        2. 換業務團隊：共用專案換成新團隊的（已記工時不搬）
        3. 專案變更時遷移相關工時記錄與進行中待辦
        """
        to_default = self.env['crm.lead']
        if 'project_id' not in vals:
            if vals.get('type') == 'opportunity':
                to_default |= self.filtered(lambda l: l.type != 'opportunity' and not l.project_id)
            if 'team_id' in vals:
                shared = self._shared_presales_projects()
                to_default |= self.filtered(
                    lambda l: l.type == 'opportunity' and l.project_id in shared)

        if 'project_id' not in vals or self.env.context.get('skip_lead_timesheet_migration'):
            result = super().write(vals)
            for lead in to_default:
                project = lead._default_presales_project()
                if project and project != lead.project_id:
                    lead.with_context(skip_lead_timesheet_migration=True).write(
                        {'project_id': project.id})
            return result

        # 捕獲變更前的專案（僅記錄實際有變更的 lead）
        old_projects = {}
        new_project_id = vals['project_id']
        for lead in self:
            if lead.project_id.id != new_project_id:
                old_projects[lead.id] = lead.project_id

        result = super().write(vals)

        if not old_projects:
            return result

        new_project = self.env['project.project'].browse(new_project_id) if new_project_id else False
        for lead in self:
            old_project = old_projects.get(lead.id)
            if not old_project:
                continue
            if new_project:
                # 有新專案 → 遷移工時
                self._migrate_lead_timesheets(lead, old_project, new_project)
            else:
                # 清空專案 → 警告孤兒工時
                self._warn_orphan_timesheets(lead, old_project)

        return result

    # ========== 工時遷移 ==========

    @api.model
    def _project_name_for_note(self, project):
        """寫在商機備註裡的專案名稱。看得到商機的人不一定看得到專案，僅受邀者可見的專案不寫名稱。"""
        return _('restricted project') if project.privacy_visibility == 'followers' else project.name

    def _get_lead_timesheets(self, lead, project):
        """取得商機在指定專案下、可搬的工時記錄

        依工時上的「商機」欄位挑（含會議記錄等非商機文件上、但關聯此商機的待辦
        所記的工時）。已開發票的工時不搬（改分析帳戶會讓發票與工時對不上）。
        """
        Line = self.env['account.analytic.line'].sudo()
        domain = [('lead_id', '=', lead.id), ('project_id', '=', project.id)]
        if 'timesheet_invoice_id' in Line._fields:
            domain.append(('timesheet_invoice_id', '=', False))
        return Line.search(domain)

    def _migrate_lead_timesheets(self, lead, old_project, new_project):
        """遷移商機相關工時記錄（與進行中待辦的專案）到新專案

        驗證失敗時在商機 chatter 發布警告，不阻止專案變更。
        """
        # 待辦的專案跟著換（之後完成登錄的工時才會進新專案）
        self.env['mail.activity'].sudo().with_context(active_test=False).search([
            ('lead_id', '=', lead.id), ('project_id', '=', old_project.id),
        ]).write({'project_id': new_project.id})

        if not new_project.allow_timesheets:
            lead.message_post(
                body=_('Timesheet migration skipped: project "%(project)s" does not have timesheets enabled.',
                       project=self._project_name_for_note(new_project)),
                message_type='comment',
                subtype_xmlid='mail.mt_note',
            )
            return

        if not new_project.account_id or not new_project.account_id.active:
            lead.message_post(
                body=_('Timesheet migration skipped: project "%(project)s" is missing a valid analytic account.',
                       project=self._project_name_for_note(new_project)),
                message_type='comment',
                subtype_xmlid='mail.mt_note',
            )
            return

        timesheets = self._get_lead_timesheets(lead, old_project)
        if not timesheets:
            return

        # 分析帳戶：新專案上的各計畫一併帶入（成本中心欄由工時的 write 清掉）
        plan_vals = {
            fname: new_project[fname].id
            for fname in timesheets._get_plan_fnames()
            if fname in new_project._fields
        }
        # 改分析帳戶會讓 Odoo 依「目前」時薪重算成本（hr_timesheet _timesheet_postprocess_values），
        # 搬家不該改歷史成本：記下原金額，搬完後只寫回 amount（只寫 amount 不會觸發重算）
        original = {line.id: line.amount for line in timesheets}
        timesheets.sudo().write({'project_id': new_project.id, **plan_vals})
        for amount, lines in timesheets.grouped(lambda l: original[l.id]).items():
            changed = lines.filtered(lambda l: l.amount != amount)
            if changed:
                changed.sudo().write({'amount': amount})

        lead.message_post(
            body=_('Migrated %(count)s timesheet entries from project "%(old)s" to "%(new)s".',
                   count=len(timesheets),
                   old=self._project_name_for_note(old_project),
                   new=self._project_name_for_note(new_project)),
            message_type='comment',
            subtype_xmlid='mail.mt_note',
        )

    def _warn_orphan_timesheets(self, lead, old_project):
        """專案被清空時，警告使用者仍有工時記錄留在舊專案"""
        timesheets = self._get_lead_timesheets(lead, old_project)
        if not timesheets:
            return

        lead.message_post(
            body=_('Project removed. %(count)s timesheet entries remain in project "%(project)s".',
                   count=len(timesheets),
                   project=self._project_name_for_note(old_project)),
            message_type='comment',
            subtype_xmlid='mail.mt_note',
        )

    # ========== 報價單 ==========

    def _prepare_opportunity_quotation_context(self):
        """從商機開報價單：商機有自己的專案就預填訂單專案（共用的售前專案不帶）。
        訂單專案由 sale_project 提供；服務產品「在專案中建立任務」時任務建在此專案。"""
        ctx = super()._prepare_opportunity_quotation_context()
        if (self.project_id and not self.project_is_shared
                and 'project_id' in self.env['sale.order']._fields):
            ctx['default_project_id'] = self.project_id.id
        return ctx

    # ========== Smart Button 動作 ==========

    def action_view_tasks(self):
        """開啟關聯專案的任務列表"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Tasks'),
            'res_model': 'project.task',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.project_id.id)],
            'context': {
                'default_project_id': self.project_id.id,
            },
        }

    def action_view_presales_timesheets(self):
        """開啟此商機的工時明細（售前投入）"""
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('hr_timesheet.timesheet_action_all')
        action.pop('path', None)
        action.update({
            'name': _('Presales Timesheets'),
            'domain': [('lead_id', '=', self.id), ('project_id', '!=', False)],
            'context': {'is_timesheet': 1, 'create': False},
        })
        return action

    def action_create_project_from_lead(self):
        """以當前商機標題建立專屬專案並回填 project_id（需求一）。

        專案名稱帶入商機標題，客戶帶入商機客戶，成本中心帶入業務團隊的。
        商機原本掛的是共用專案（售前專案／預設工時專案）時一樣可建立，
        回填後工時與進行中待辦會自動從共用專案搬過來。
        商機已有自己的專案則不重複建立。
        """
        self.ensure_one()
        if self.project_id and not self.project_is_shared:
            return self.action_view_tasks()

        vals = {
            'name': self.name or _('New Project'),
            'partner_id': self.partner_id.id or False,
            'company_id': self.company_id.id or self.env.company.id,
        }
        company = self.company_id or self.env.company
        column = company._activity_cost_center_column()
        cost_center = self.team_id.cost_center_account_id
        if column and cost_center and column in self.env['project.project']._fields:
            vals[column] = cost_center.id
        project = self.env['project.project'].create(vals)
        self.project_id = project.id

        return {
            'type': 'ir.actions.act_window',
            'name': _('Project'),
            'res_model': 'project.project',
            'res_id': project.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }
