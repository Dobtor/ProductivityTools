# -*- coding: utf-8 -*-
"""名詞對照：讓逐字稿與 AI 摘要寫對專有名詞（公司名、產品名、人名、系統名…）。

三個來源合併成一份對照：
1. 共用名詞（全公司，會議記錄 › 名詞對照）
2. 這份會議記錄自己的名詞
3. 自動帶入：與會者、客戶公司、會議標題（子模組可經 _glossary_auto_terms 擴充，例如商機名稱）

用在兩處：
- 逐字稿：把「常被聽成」的寫法換成正確寫法（保留原文，可還原）；辨識完成時自動套用
- AI 摘要：對照表與與會者名單一起交給 AI，讓它依上下文修正沒列到的錯字
"""
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_SPLIT_RE = re.compile(r'[,，、;；\n]+')


def split_variants(text):
    return [v.strip() for v in _SPLIT_RE.split(text or '') if v.strip()]


class NoteGlossaryTerm(models.Model):
    _name = 'note.glossary.term'
    _description = 'Glossary Term'
    _order = 'sequence, term, id'

    term = fields.Char(string='Correct Term', required=True,
                       help='How the word should be written, e.g. 晶璽')
    variants = fields.Char(
        string='Often Misheard As',
        help='Wrong spellings the speech recognition tends to produce, separated by commas, '
             'e.g. 金喜, 金璽. They are replaced by the correct term in the transcript.')
    description = fields.Char(
        string='Notes for AI',
        help='Optional context for the AI summary, e.g. "client company" or "our ERP product".')
    note_id = fields.Many2one(
        'note.note', string='Meeting Minutes', ondelete='cascade', index=True,
        help='Leave empty to share the term with all meeting minutes.')
    company_id = fields.Many2one('res.company', string='Company', index=True,
                                 default=lambda self: self.env.company)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.constrains('term', 'variants')
    def _check_variants(self):
        for rec in self:
            if rec.term and rec.term.strip() in split_variants(rec.variants):
                raise UserError(_('"%s" cannot be both the correct term and a misheard variant.', rec.term))


class NoteTranscriptSegment(models.Model):
    _inherit = 'note.transcript.segment'

    original_text = fields.Text(
        string='Original Text', readonly=True, copy=False,
        help='Text as produced by speech recognition, before glossary corrections.')


class NoteNote(models.Model):
    _inherit = 'note.note'

    glossary_term_ids = fields.One2many(
        'note.glossary.term', 'note_id', string='Glossary',
        help='Terms for this meeting only. Shared terms are under Meeting Minutes › Glossary.')

    # ===== 對照表 =====
    def _glossary_auto_terms(self):
        """自動帶入的名詞：與會者、客戶公司、會議標題。子模組可擴充。"""
        self.ensure_one()
        terms = []
        events = self.sudo().calendar_event_ids
        for partner in events.partner_ids | self.customer_partner_ids:
            if partner.name:
                terms.append({'term': partner.name, 'variants': [],
                              'description': _('Company') if partner.is_company else _('Attendee')})
        if events[:1].name:
            terms.append({'term': events[:1].name, 'variants': [], 'description': _('Meeting title')})
        return terms

    def _get_glossary(self):
        """合併後的對照：[{'term', 'variants': [...], 'description'}]，同一正確寫法只留一筆。"""
        self.ensure_one()
        company = self.company_id or self.env.company
        records = self.env['note.glossary.term'].sudo().search([
            '|', ('note_id', '=', self.id),
                 '&', ('note_id', '=', False), ('company_id', 'in', [company.id, False]),
        ])
        merged = {}
        for item in ([{'term': r.term.strip(), 'variants': split_variants(r.variants),
                       'description': r.description or ''} for r in records]
                     + self._glossary_auto_terms()):
            term = (item['term'] or '').strip()
            if not term:
                continue
            entry = merged.setdefault(term, {'term': term, 'variants': [], 'description': ''})
            entry['variants'] += [v for v in item['variants'] if v not in entry['variants'] and v != term]
            entry['description'] = entry['description'] or item.get('description') or ''
        return list(merged.values())

    def _glossary_replacements(self):
        """誤聽 → 正確寫法；長的先換，避免短詞先吃掉長詞的一部分。"""
        pairs = [(v, g['term']) for g in self._get_glossary() for v in g['variants']]
        return sorted(pairs, key=lambda p: len(p[0]), reverse=True)

    # ===== 套用到逐字稿 =====
    def _apply_glossary_to_segments(self, segments):
        """回傳實際被更正的段數。原文存在 original_text（只存第一次），可還原。"""
        self.ensure_one()
        pairs = self._glossary_replacements()
        if not pairs:
            return 0
        changed = 0
        for seg in segments:
            text = seg.text or ''
            new = text
            for wrong, right in pairs:
                new = new.replace(wrong, right)
            if new != text:
                vals = {'text': new}
                if not seg.original_text:
                    vals['original_text'] = text
                seg.write(vals)
                changed += 1
        return changed

    def action_apply_glossary(self):
        self.ensure_one()
        changed = self._apply_glossary_to_segments(self.transcript_ids)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'success' if changed else 'info',
                'message': _('%s transcript segment(s) corrected. Generate the summary again to use the corrections.', changed)
                if changed else _('Nothing to correct: no misheard variants found in the transcript.'),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_restore_transcript_original(self):
        self.ensure_one()
        segments = self.transcript_ids.filtered('original_text')
        for seg in segments:
            seg.write({'text': seg.original_text, 'original_text': False})
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'info',
                'message': _('%s segment(s) restored to the original recognition text.', len(segments)),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    # ===== 帶進 AI 摘要 =====
    def _summary_glossary_context(self):
        """放在摘要指示最前面：專有名詞對照與與會者，讓 AI 依此修正錯字。"""
        self.ensure_one()
        glossary = self._get_glossary()
        if not glossary:
            return ''
        lines = [
            '## 專有名詞對照',
            '逐字稿由語音辨識產生，可能把下列名詞寫錯（包含發音相近的錯字）。'
            '摘要中一律使用正確寫法；看到發音相近、語意符合的詞，也請改成正確寫法。',
        ]
        for g in glossary:
            line = f"- {g['term']}"
            if g['description']:
                line += f"（{g['description']}）"
            if g['variants']:
                line += '：可能被寫成 ' + '、'.join(g['variants'])
            lines.append(line)
        return '\n'.join(lines) + '\n\n'


class NoteRecording(models.Model):
    _inherit = 'note.recording'

    def _save_segments(self, segments):
        result = super()._save_segments(segments)
        # 辨識完成就自動套用名詞對照（原文保留，可在逐字稿分頁還原）
        note = self.note_id
        if note:
            note._apply_glossary_to_segments(
                self.env['note.transcript.segment'].search([('recording_id', '=', self.id)]))
        return result
