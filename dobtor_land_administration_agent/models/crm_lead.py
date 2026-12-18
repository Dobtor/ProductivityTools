# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import UserError


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    def _is_land_ui(self):
        """是否使用地政畫面：從地政選單進來（land_ui），或使用者是地政同仁。

        其他人（例如只有業務權限、從 CRM 進來）維持原生商機流程。
        """
        return bool(self.env.context.get('land_ui')) or self.env.user.has_group(
            'dobtor_land_administration_agent.group_land_user')

    @api.model
    def get_views(self, views, options=None):
        """載入地政諮詢視圖時，把前端收到的欄位名稱與提示換成地政用語。

        清單標題的提示、自訂篩選與分組用的是欄位原文，視圖上改不到（<list> 不接受 help）。
        只改這次的回傳值，原生商機畫面不受影響；網頁載入視圖時不會帶 land_ui，所以用視圖判斷。
        """
        result = super().get_views(views, options)
        land_view = self.env.ref('dobtor_land_administration_agent.consult_view_list', raise_if_not_found=False)
        if land_view and land_view.id in [view_id for view_id, _type in views]:
            labels = {
                'name': (_("Consultation"), False),
                'partner_id': (_("Client"), _("The person or company asking for advice.")),
                'project_id': (_("Case"), False),
                'project_type_id': (_("Case Type"), False),
                'project_party_ids': (_("Case Parties"), False),
                'tag_ids': (_("Expected Services"), _("Services the client may need.")),
                'user_id': (_("Received By"), False),
                'source_id': (_("Source"), _("How the client heard about us.")),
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
        if self._is_land_ui():
            return self.env.ref('dobtor_land_administration_agent.mt_consult_create')
        return super()._creation_subtype()

    def _creation_message(self):
        return _("Consultation recorded") if self._is_land_ui() else super()._creation_message()

    def _track_subtype(self, init_values):
        subtype = super()._track_subtype(init_values)
        if subtype and self._is_land_ui():
            for native, land in (('crm.mt_lead_won', 'mt_consult_engaged'),
                                 ('crm.mt_lead_lost', 'mt_consult_not_engaged'),
                                 ('crm.mt_lead_restored', 'mt_consult_reopened')):
                if subtype == self.env.ref(native, raise_if_not_found=False):
                    return self.env.ref(f'dobtor_land_administration_agent.{land}')
        return subtype

    def _get_open_lead_action(self):
        action = super()._get_open_lead_action()
        if self._is_land_ui():
            action.update({
                'name': _("Consultation"),
                'views': [(self.env.ref('dobtor_land_administration_agent.consult_view_form').id, 'form')],
                'context': {'land_ui': True, 'default_type': 'opportunity'},
            })
        return action

    def action_engage(self):
        # 只換成地政用語的提示；檢查與立案流程都在 dobtor_mail_activity_crm
        self.ensure_one()
        if self._is_land_ui() and not self.has_project and not (self.partner_id and self.project_type_id):
            raise UserError(_("Fill in the client and the case type before opening the case."))
        return super().action_engage()
