# -*- coding: utf-8 -*-
"""邊錄邊記：手記（會議內容）與逐字稿合併交給 AI 摘要。

手記的標記（由編輯器指令插入）：
- 時間標記 ``[14:05]``：當下的時鐘時間；逐字稿交給 AI 時也用時鐘時間，兩邊對得上
- ``<p class="o_mm_point">📌 重點：…</p>``：會議中說了／決定了什麼
- ``<p class="o_mm_thought">💡 想法：…</p>``：記錄者當下的判斷、疑問（內部，不給客戶看）

AI 摘要的「記錄者觀點與後續想法」一節包在 ``.o_mm_internal``；套用到內容後，
入口網站與 PDF（給客戶看的）會拿掉 ``.o_mm_internal`` 與 ``.o_mm_thought``。
"""
import re
from datetime import timedelta

from lxml import html as lxml_html
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.tools import html2plaintext, is_html_empty

INTERNAL_CLASSES = ('o_mm_internal', 'o_mm_thought')
AI_SUMMARY_CLASS = 'o_mm_ai_summary'
INTERNAL_HEADING_RE = re.compile(r'記錄者觀點|Recorder.?s (Notes|Thoughts)', re.I)


def _has_class(el, cls):
    return cls in (el.get('class') or '').split()


def _parse(html):
    return lxml_html.fragment_fromstring(str(html or ''), create_parent='div')


def _serialize(root):
    return ''.join(lxml_html.tostring(child, encoding='unicode') for child in root) \
        if len(root) else (root.text or '')


class NoteNote(models.Model):
    _inherit = 'note.note'

    memo_external = fields.Html(
        string='Content (for clients)', compute='_compute_memo_external', sanitize=False,
        help='Meeting content without internal parts (recorder thoughts), shown on the portal and PDF.')

    @api.depends('memo')
    def _compute_memo_external(self):
        for note in self:
            note.memo_external = Markup(self._strip_classes(note.memo, INTERNAL_CLASSES)) if note.memo else note.memo

    @api.model
    def _strip_classes(self, html, classes):
        if is_html_empty(html):
            return html or ''
        root = _parse(html)
        for el in list(root.iter()):
            if el is not root and any(_has_class(el, c) for c in classes):
                el.drop_tree()
        return _serialize(root)

    # ===== 手記 → AI =====
    def _memo_notes_for_llm(self):
        """手記純文字（不含先前套用進來的 AI 摘要）；沒有實質內容回傳空字串。"""
        self.ensure_one()
        if is_html_empty(self.memo):
            return ''
        text = html2plaintext(self._strip_classes(self.memo, (AI_SUMMARY_CLASS,)))
        text = '\n'.join(line.rstrip() for line in text.splitlines())
        text = re.sub(r'\n{3,}', '\n\n', text).strip()
        # 只有範本章節標題、會議名稱、時間標記，沒寫實際內容的手記不算
        boilerplate = {self.name or ''}
        for body in self.env['note.template'].sudo().with_context(active_test=False).search([]).mapped('body'):
            boilerplate.update(l.strip(' *-#•\t') for l in html2plaintext(body or '').splitlines())
        for line in text.splitlines():
            core = line.strip(' *-#•\t')
            if core and core not in boilerplate and not re.fullmatch(r'\[\d{1,2}:\d{2}\]', core):
                return text
        return ''

    def _transcript_clock_base(self):
        starts = self.recording_ids.filtered('record_start').mapped('record_start')
        return min(starts) if starts else False

    def _summary_notes_context(self, notes):
        """摘要指示中「記錄者手記」與合併規則。"""
        if not notes:
            return ''
        return (
            '## 記錄者手記\n'
            '以下是記錄者在會議中親手記下的內容。[HH:MM] 是當下的時鐘時間，逐字稿每行前面也是時鐘時間，'
            '可用來對照；「📌」開頭的段落是重點（會議中說了或決定了什麼），「💡」開頭的段落是記錄者當下的想法（判斷與疑問）。\n'
            '合併規則：\n'
            '1. 以手記決定什麼是重點：手記記到的事項，摘要一定要涵蓋；再用逐字稿補足細節、修正手記裡記錯的數字或名稱。\n'
            '2. 手記與逐字稿內容有出入時，不要自行決定，列在「待釐清事項」。\n'
            '3. 「💡」想法是記錄者個人觀點，不可寫成與會者的發言；在摘要最後另立一節「記錄者觀點與後續想法」。\n'
            '4. 摘要最後加一節「待釐清事項」（沒有就寫「無」）。\n\n'
            '```\n' + notes + '\n```\n\n'
        )

    # ===== 摘要結果 =====
    @api.model
    def _summary_mark_internal(self, html):
        """把「記錄者觀點」那一節（標題到下一個同級以上標題）包進 .o_mm_internal。"""
        if is_html_empty(html):
            return html
        root = _parse(html)
        headings = [el for el in root if el.tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6')]
        for heading in headings:
            if not INTERNAL_HEADING_RE.search(heading.text_content() or ''):
                continue
            level = int(heading.tag[1])
            wrapper = lxml_html.Element('div', {'class': 'o_mm_internal'})
            heading.addprevious(wrapper)
            node = heading
            while node is not None:
                nxt = node.getnext()
                wrapper.append(node)
                if nxt is None or (nxt.tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6') and int(nxt.tag[1]) <= level):
                    break
                node = nxt
            break
        return _serialize(root)

    def action_apply_summary_to_memo(self):
        """摘要放在內容最上方，原本的手記完整保留在下方「原始手記」；重複套用會換掉上次的摘要。"""
        self.ensure_one()
        from odoo.exceptions import UserError
        if self.is_locked:
            raise UserError(_('Meeting minutes is locked. Cannot modify content.'))
        if is_html_empty(self.meeting_summary):
            raise UserError(_('No summary available to apply.'))
        notes = self._strip_classes(self.memo, (AI_SUMMARY_CLASS,)) if self.memo else ''
        notes_root = _parse(notes)
        # 上次套用留下的「原始手記」標題不要重複
        for el in list(notes_root):
            if el.tag in ('h2', 'h3') and (el.text_content() or '').strip() == _('Original Notes'):
                notes_root.remove(el)
        notes = _serialize(notes_root)
        parts = [
            Markup('<div class="%s"><h2>%s</h2>%s</div>') % (
                AI_SUMMARY_CLASS, _('AI Meeting Summary'), Markup(self.meeting_summary)),
        ]
        if not is_html_empty(notes):
            parts.append(Markup('<h3>%s</h3>%s') % (_('Original Notes'), Markup(notes)))
        self.memo = Markup('').join(parts)
        return True
