# -*- coding: utf-8 -*-

import logging

from odoo import api, models, _

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    """銷售訂單擴展

    覆寫 action_confirm()，在訂單確認（專案已建立）後，
    自動將 SO 關聯的專案回寫到 CRM 商機的 project_id 欄位。

    回寫規則：
    - 商機尚無專案，或專案為共用專案（業務團隊售前專案／公司預設工時表專案）
      → 直接覆寫（售前工時隨之搬到交付專案）
    - 商機已有非預設專案且與 SO 專案不同 → 僅發 chatter 通知
    - SO 有多個專案 → 不自動回寫，發通知讓使用者手動選擇

    （dobtor_mail_activity_crm。）
    """
    _inherit = 'sale.order'

    def action_confirm(self):
        """確認銷售訂單並將專案回寫至 CRM 商機

        在 super() 之後執行，確保 sale_project 已完成專案/任務建立。
        opportunity_id 由 sale_crm（必要 depends）提供，直接存取。
        project_id / project_ids 由 sale_project（非必要）提供，防禦性存取。
        """
        res = super().action_confirm()

        for order in self:
            if not order.opportunity_id:
                continue

            # 取得 SO 關聯的專案（sale_project 提供，防禦性存取）
            so_project = getattr(order, 'project_id', False)
            project_ids = getattr(order, 'project_ids', False)

            if not so_project and project_ids:
                if len(project_ids) == 1:
                    so_project = project_ids
                else:
                    # 多個專案 → 不自動回寫，通知使用者
                    order.opportunity_id.message_post(
                        body=_(
                            'Sales order %(order)s created %(count)s projects. '
                            'Please manually select the appropriate project for this lead.',
                            order=order.name,
                            count=len(project_ids),
                        ),
                        message_type='comment',
                        subtype_xmlid='mail.mt_note',
                    )
                    continue

            if not so_project:
                continue

            lead = order.opportunity_id

            if not lead.project_id or lead.project_is_shared:
                # 商機無專案或仍為共用專案（售前專案／公司預設工時專案）→ 自動回寫；
                # 回寫會把售前工時與進行中待辦搬到交付專案
                lead.write({'project_id': so_project.id})
            elif lead.project_id != so_project:
                # 商機已有不同的非預設專案 → 發 chatter 通知
                lead.message_post(
                    body=_(
                        'Sales order %(order)s is associated with project "%(so_project)s", '
                        'which differs from current project "%(lead_project)s".',
                        order=order.name,
                        so_project=lead._project_name_for_note(so_project),
                        lead_project=lead._project_name_for_note(lead.project_id),
                    ),
                    message_type='comment',
                    subtype_xmlid='mail.mt_note',
                )

        return res


class SaleOrderLine(models.Model):
    """訂單明細 × 成本中心：依業務團隊的成本中心記分析帳戶 → 營收記到部門。

    與 sale_project 帶專案分析帳戶的作法相同：已有該計畫的帳戶就不加
    （手選或專案帶入的優先），否則加到每一組分配上。
    """
    _inherit = 'sale.order.line'

    @api.depends('order_id.team_id')
    def _compute_analytic_distribution(self):
        super()._compute_analytic_distribution()
        Account = self.env['account.analytic.account']
        for line in self:
            if line.display_type or not line.product_id:
                continue
            cost_center = line.order_id.team_id.cost_center_account_id
            if not cost_center:
                continue
            distribution = line.analytic_distribution or {}
            applied_plans = Account.browse(list({
                int(account_id) for key in distribution for account_id in key.split(',')
                if account_id
            })).exists().root_plan_id
            if cost_center.root_plan_id in applied_plans:
                continue
            if distribution:
                line.analytic_distribution = {
                    f"{key},{cost_center.id}": percentage
                    for key, percentage in distribution.items()
                }
            else:
                line.analytic_distribution = {str(cost_center.id): 100}
