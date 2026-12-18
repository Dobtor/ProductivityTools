# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    dobtor_activity_card_mode = fields.Selection(
        [('standard', 'Standard'), ('compact', 'Compact')],
        string='To-do Cards', default='standard', required=True,
        help='Compact cards show only the summary, what the to-do belongs to, its due date '
             'and the actions, so that a whole week fits on one screen.',
    )


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type='form', **options):
        key = super()._get_view_cache_key(view_id, view_type, **options)
        if view_type == 'kanban':
            # 換哪一張由公司設定決定，快取要分開
            key += (self.env.company.dobtor_activity_card_mode,)
        return key

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        """公司設定為精簡時，標準待辦看板換成精簡卡片；其他看板不受影響。"""
        if view_type == 'kanban' and view_id and self.env.company.dobtor_activity_card_mode == 'compact':
            xmlid_to_id = self.env['ir.model.data']._xmlid_to_res_id
            if view_id == xmlid_to_id('dobtor_mail_activity.mail_activity_view_kanban_schedule'):
                view_id = xmlid_to_id('dobtor_mail_activity.mail_activity_view_kanban_compact') or view_id
        return super()._get_view(view_id, view_type, **options)


class ResConfigSettings(models.TransientModel):
    """系統設定擴展

    工時相關設定（啟用工時記錄、預設工時專案）在 dobtor_mail_activity_project。
    """
    _inherit = 'res.config.settings'

    group_weekly_report = fields.Boolean(
        string='Enable Weekly Report Management',
        implied_group='dobtor_mail_activity.group_weekly_report',
    )
    dobtor_activity_card_mode = fields.Selection(
        related='company_id.dobtor_activity_card_mode', readonly=False, required=True,
    )
