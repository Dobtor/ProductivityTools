# -*- coding: utf-8 -*-
from odoo import api, fields, models


class AccountAnalyticLine(models.Model):
    """工時表記錄擴展

    - activity_id：關聯工時記錄與待辦事項（完成精靈可多次登錄工時）。
    - 工時不記「成本中心」計畫：公司設了成本中心分析計畫時，工時（有專案的明細）
      一律清掉該計畫那一欄。薪資實際成本記在成本中心，工時分攤成本記在專案計畫；
      工時若也帶成本中心，同一份人力成本會在成本中心被算兩次。
      Odoo 建立工時時會把專案上所有分析計畫的欄位抄到工時
      （hr_timesheet._timesheet_preprocess_get_accounts），所以要在建立／修改後清。

    （dobtor_mail_activity_project：待辦 × 工時表整合。）
    """
    _inherit = 'account.analytic.line'

    activity_id = fields.Many2one(
        'mail.activity',
        string='Related Activity',
        index=True,
        ondelete='set null',
        help='The activity that created this timesheet entry',
    )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._strip_cost_center_from_timesheets()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('activity_cost_center_stripping'):
            self._strip_cost_center_from_timesheets()
        return res

    def _strip_cost_center_from_timesheets(self):
        for company, lines in self.filtered('project_id').grouped('company_id').items():
            column = company._activity_cost_center_column() if company else False
            if not column or column not in self._fields:
                continue
            carrying = lines.filtered(lambda line: line[column])
            if carrying:
                carrying.with_context(activity_cost_center_stripping=True).sudo().write(
                    {column: False})
