# -*- coding: utf-8 -*-
from odoo import api, models


class MailActivityCreateWizard(models.TransientModel):
    """從會議記錄開「建立待辦」：預填專案、客戶；編輯器「/建立待辦」（必選目標
    文件、目標未知）時，目標文件也預填。使用者已選的值優先（只填空欄）。"""
    _inherit = 'mail.activity.create.wizard'

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        note = self.env['note.note'].browse(res.get('note_id') or []).exists()
        if not note or note.note_type != 'meeting':
            return res
        prefill = self._meeting_prefill(note)
        target = prefill.pop('target_ref', False)
        for fname, value in prefill.items():
            if fname in fields_list and value and not res.get(fname):
                res[fname] = value
        if (target and 'target_ref' in fields_list and res.get('target_required')
                and not res.get('res_known') and not res.get('target_ref')):
            res['target_ref'] = target
        return res

    @api.model
    def _meeting_prefill(self, note):
        """{欄位: 值}，target_ref 為 'model,id'。dobtor_meeting_minutes_crm 覆寫（商機優先）。"""
        project = note.project_id
        vals = {
            'project_id': project.id,
            'partner_id': project.partner_id.id or note.customer_partner_ids[:1].id,
        }
        if project and self._target_allowed('project.project'):
            vals['target_ref'] = 'project.project,%s' % project.id
        return vals

    @api.model
    def _target_allowed(self, model_name):
        return model_name in dict(self._selection_target_model())
