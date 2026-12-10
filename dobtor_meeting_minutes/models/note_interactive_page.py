# -*- coding: utf-8 -*-
"""筆記互動頁：整份 HTML（含 JavaScript）嵌在筆記內容裡操作。

- 筆記內文只存 data-embedded="interactivePage" 與頁面編號；script／iframe 會被 sanitize 清掉，
  所以 HTML 存在這個模型，由前端元件放進 sandbox iframe 執行（見 editor/interactive_page）。
- HTML 是純文字（fields.Text），後端不渲染、也沒有任何網址會直接吐出它，
  程式碼不會在 Odoo 的網域下執行。
- 一般使用者對本模型沒有存取權，一律走 load_page／save_page：讀看筆記的讀取權，
  寫要有「互動頁作者」群組＋筆記的寫入權。
"""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

MAX_BYTES = 5 * 1024 * 1024
AUTHOR_GROUP = 'dobtor_meeting_minutes.group_interactive_page_author'


class NoteInteractivePage(models.Model):
    _name = 'note.interactive.page'
    _description = 'Note Interactive Page'
    _order = 'id desc'

    name = fields.Char(string='Title', required=True)
    note_id = fields.Many2one(
        'note.note', string='Note', required=True, ondelete='cascade', index=True)
    html = fields.Text(string='HTML', required=True)

    def _note_as_user(self):
        # self 是 sudo 的，權限要用目前使用者身分看筆記
        self.ensure_one()
        return self.env(su=False)['note.note'].browse(self.note_id.id)

    @api.model
    def _can_author(self, note):
        return self.env.user.has_group(AUTHOR_GROUP) and note.has_access('write')

    @api.model
    def load_page(self, page_id):
        """顯示用：看得到筆記才讀得到；不存在與沒權限同樣回 False，不透露差別。"""
        page = self.sudo().browse(int(page_id or 0)).exists()
        if not page:
            return False
        note = page._note_as_user()
        if not note.has_access('read'):
            return False
        return {
            'id': page.id,
            'name': page.name,
            'html': page.html,
            'note_id': note.id,
            'can_edit': self._can_author(note),
        }

    @api.model
    def save_page(self, note_id, name, html, page_id=False):
        """上傳新頁，或以新檔取代同一篇筆記上的既有頁；回傳頁面編號。"""
        note = self.env['note.note'].browse(int(note_id or 0)).exists()
        if not note:
            raise UserError(_('Please save the note first.'))
        if not self.env.user.has_group(AUTHOR_GROUP):
            raise AccessError(_('Only interactive page authors can insert interactive pages.'))
        note.check_access('write')
        name = (name or '').strip() or _('Interactive Page')
        if not isinstance(html, str) or not html.strip():
            raise UserError(_('The HTML file is empty.'))
        if len(html.encode('utf-8', 'replace')) > MAX_BYTES:
            raise UserError(_('The HTML file exceeds %s MB.', MAX_BYTES // (1024 * 1024)))
        # PostgreSQL 的文字欄位不收 NUL
        vals = {'name': name, 'html': html.replace('\x00', '')}
        if page_id:
            page = self.sudo().browse(int(page_id)).exists()
            # 從別篇複製貼上來的嵌入指向原筆記的頁面：不可從這裡覆蓋
            if not page or page.note_id != note:
                raise AccessError(_('This interactive page belongs to another note.'))
            page.write(vals)
            return page.id
        return self.sudo().create(dict(vals, note_id=note.id)).id
