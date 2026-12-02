# -*- coding: utf-8 -*-
"""工時成本金額只給「工時成本：可看金額」群組看（畫面與報表層）。

工時成本＝時數 × 時薪，可反推個人薪資。做法是在 `_get_view` 替工時相關畫面裡的成本欄位加上群組：
Odoo 會把「所有群組」的畫面快取起來，送給使用者前再依群組拿掉受限節點，所以涵蓋所有模組
（hr_timesheet、sale_timesheet、本 repo 的報表）的工時畫面，不必相依那些模組。

刻意不在核心欄位 account.analytic.line.amount 上加 groups：分析帳戶餘額（analytic，非系統權限計算）、
帳單退回草稿（account 讀分析明細金額）等會計流程會對非成員出錯。已知限制：會呼叫 API 的人仍讀得到。
"""
from odoo import api, models

COST_VIEWER_GROUP = 'dobtor_mail_activity_project.group_timesheet_cost_viewer'

# 視為「工時畫面」的模組（畫面外部識別碼的模組前綴）
TIMESHEET_VIEW_MODULES = (
    'hr_timesheet', 'sale_timesheet', 'project_timesheet_holidays', 'timesheet_grid',
    'hr_timesheet_attendance', 'dobtor_mail_activity_project', 'dobtor_mail_activity_crm',
    'dobtor_hr_timesheet_cost', 'dobtor_hr_timesheet_cost_payroll',
)


def restrict_cost_fields(arch, field_names):
    for node in arch.iter('field'):
        if node.get('name') in field_names:
            node.set('groups', COST_VIEWER_GROUP)
    return arch


class AccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    @api.model
    def _is_timesheet_view(self, view, arch):
        xmlid = view.sudo().get_external_id().get(view.id, '') if view else ''
        if xmlid.split('.')[0] in TIMESHEET_VIEW_MODULES:
            return True
        return any(node.get('widget') == 'timesheet_uom' for node in arch.iter('field'))

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if self._is_timesheet_view(view, arch):
            restrict_cost_fields(arch, ('amount',))
        return arch, view


class TimesheetsAnalysisReport(models.Model):
    _inherit = 'timesheets.analysis.report'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        # amount＝工時成本；margin（sale_timesheet）＝收入 − 成本，同樣可反推
        restrict_cost_fields(arch, ('amount', 'margin'))
        return arch, view


class ProjectProject(models.Model):
    _inherit = 'project.project'

    def _show_profitability(self):
        return super()._show_profitability() and self.env.user.has_group(COST_VIEWER_GROUP)
