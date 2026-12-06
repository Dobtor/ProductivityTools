# -*- coding: utf-8 -*-
"""Industry template, opportunity part: CRM stages.

Existing stages are kept. Stages with the same name are reused; the won stage is reused when
one exists. New stages are placed around 「提案」 (聯繫、訪談 before, 審約 after); the whole
pipeline is renumbered once, only when the template actually added a stage.
"""
from odoo import api, models

SOFTWARE_CRM_BEFORE = ['聯繫', '訪談']
SOFTWARE_CRM_ANCHOR = '提案'
SOFTWARE_CRM_AFTER = ['審約']
SOFTWARE_CRM_WON = '簽約'


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _dobtor_activity_template_load(self, code):
        parts = super()._dobtor_activity_template_load(code)
        if code == 'software':
            self._dobtor_crm_template_software()
            parts.append('crm_stages')
        return parts

    @api.model
    def _dobtor_crm_template_software(self):
        Stage = self.env['crm.stage'].sudo()
        stages = Stage.search([], order='sequence, id')
        by_name = {s.name: s for s in stages}
        created = Stage.browse()
        chain = []
        for name in SOFTWARE_CRM_BEFORE + [SOFTWARE_CRM_ANCHOR] + SOFTWARE_CRM_AFTER:
            stage = by_name.get(name)
            if not stage:
                stage = Stage.create({'name': name})
                created |= stage
            chain.append(stage)
        won = stages.filtered('is_won')[:1] or by_name.get(SOFTWARE_CRM_WON)
        if not won:
            won = Stage.create({'name': SOFTWARE_CRM_WON, 'is_won': True})
            created |= won
        if not created:
            return
        # 排序：既有階段維持原順序，範本階段整串放在原本「提案」的位置（沒有就放在成交階段前面）
        chain_ids = {s.id for s in chain}
        others = [s for s in stages if s.id not in chain_ids and s != won]
        anchor = by_name.get(SOFTWARE_CRM_ANCHOR)
        if anchor:
            pos = len([s for s in others if (s.sequence, s.id) < (anchor.sequence, anchor.id)])
        else:
            pos = len([s for s in others if not s.is_won and s.sequence <= won.sequence])
        # 成交階段緊接在範本階段之後，其餘（例如「已結束」）照原順序排在後面
        tail = [s for s in others[pos:]]
        ordered = others[:pos] + chain + [won] + tail
        for idx, stage in enumerate(ordered, start=1):
            if stage.sequence != idx * 10:
                stage.sequence = idx * 10
