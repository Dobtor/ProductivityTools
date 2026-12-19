# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import UserError

from .land_environment import is_land


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    @api.model
    def get_views(self, views, options=None):
        """前端收到的欄位名稱與提示改成諮詢表單上的說法。

        清單標題的提示、自訂篩選與分組用的是欄位原文，視圖上改不到（<list> 不接受 help）。
        """
        result = super().get_views(views, options)
        if is_land(self.env):
            labels = {
                'name': (_("Consultation"), False),
                'partner_id': (_("Client"), _("The person or company asking for advice.")),
                'project_id': (_("Case"), False),
                'project_type_id': (_("Case Type"), False),
                'project_party_ids': (_("Case Parties"), False),
                'tag_ids': (_("Expected Services"), _("Services the client may need.")),
                'user_id': (_("Received By"), False),
                'source_id': (_("Source"), _("How the client heard about us.")),
                'lost_reason_id': (_("Reason for Not Engaging"), False),
            }
            fields_info = result['models']['crm.lead']['fields']
            for name, (label, help_text) in labels.items():
                if name in fields_info:
                    fields_info[name] = dict(fields_info[name], string=label, help=help_text)
            # 潛在客戶挖掘是業務功能，不列在自訂篩選與分組
            if 'lead_mining_request_id' in fields_info:
                fields_info['lead_mining_request_id'] = dict(
                    fields_info['lead_mining_request_id'], searchable=False, groupable=False)
        return result

    # ------------------------------------------------------------------ 聊天區用語
    def _creation_subtype(self):
        return self.env.ref('dobtor_land_administration_agent.mt_consult_create')

    def _creation_message(self):
        return _("Consultation recorded")

    def _track_subtype(self, init_values):
        subtype = super()._track_subtype(init_values)
        if subtype:
            for native, land in (('crm.mt_lead_won', 'mt_consult_engaged'),
                                 ('crm.mt_lead_lost', 'mt_consult_not_engaged'),
                                 ('crm.mt_lead_restored', 'mt_consult_reopened')):
                if subtype == self.env.ref(native, raise_if_not_found=False):
                    return self.env.ref(f'dobtor_land_administration_agent.{land}')
        return subtype

    def _get_open_lead_action(self):
        action = super()._get_open_lead_action()
        if is_land(self.env):
            action.update({
                'name': _("Consultation"),
                'views': [(self.env.ref('dobtor_land_administration_agent.consult_view_form').id, 'form')],
                'context': {'default_type': 'opportunity'},
            })
        return action

    def action_engage(self):
        # 只換成地政用語的提示；檢查與立案流程都在 dobtor_mail_activity_crm
        self.ensure_one()
        if not self.has_project and not (self.partner_id and self.project_type_id):
            raise UserError(_("Fill in the client and the case type before opening the case."))
        return super().action_engage()
