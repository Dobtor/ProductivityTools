# -*- coding: utf-8 -*-
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date, html2plaintext, is_html_empty

# 範本內可用的佔位符（中英文皆可）→ 由會議記錄關聯的行事曆活動帶出
PLACEHOLDERS = {
    'meeting_name': ('{會議名稱}', '{meeting_name}'),
    'date': ('{日期}', '{date}'),
    'attendees': ('{與會者}', '{attendees}'),
    'customers': ('{客戶}', '{customers}'),
}


class NoteTemplate(models.Model):
    """筆記／會議記錄內容範本

    - 共用範本：擁有者留空，所有內部使用者可用；只有管理者能建立、修改、設為預設
    - 個人範本：擁有者是自己，只有自己看得到
    - 預設範本：每種類型（筆記／會議記錄）一個，新建時自動帶入
    """
    _name = 'note.template'
    _description = 'Note Template'
    _order = 'sequence, name, id'

    name = fields.Char(string='Name', required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    note_type = fields.Selection([
        ('note', 'Note'),
        ('meeting', 'Meeting Minutes'),
        ('all', 'Notes and Meeting Minutes'),
    ], string='Used For', required=True, default='all')
    body = fields.Html(string='Content', sanitize_style=True)
    user_id = fields.Many2one(
        'res.users', string='Owner', index=True,
        default=lambda self: self._default_owner(),
        help='Leave empty to share the template with everyone. '
             'Personal templates are only visible to their owner.')
    is_shared = fields.Boolean(string='Shared', compute='_compute_is_shared',
                               inverse='_inverse_is_shared')
    is_default = fields.Boolean(
        string='Default',
        help='Loaded automatically into new notes / meeting minutes of this type. '
             'Only one shared default per type and company.')
    company_id = fields.Many2one('res.company', string='Company', index=True,
                                 default=lambda self: self.env.company)

    @api.model
    def _default_owner(self):
        # 管理者建的預設是共用；一般使用者只能建個人範本（記錄規則也會擋）
        return False if self._is_manager() else self.env.user

    @api.model
    def _is_manager(self):
        return self.env.su or self.env.user.has_group('dobtor_mail_activity.group_activity_manager')

    @api.depends('user_id')
    def _compute_is_shared(self):
        for template in self:
            template.is_shared = not template.user_id

    def _inverse_is_shared(self):
        for template in self:
            if template.is_shared:
                template.user_id = False
            elif not template.user_id:
                template.user_id = self.env.user

    @api.constrains('is_default', 'user_id', 'note_type', 'company_id', 'active')
    def _check_default(self):
        for template in self.filtered('is_default'):
            if template.user_id:
                raise ValidationError(_('Only shared templates can be the default.'))
            types = ['note', 'meeting'] if template.note_type == 'all' else [template.note_type]
            for note_type in types:
                # 不分公司的預設與任何公司的預設都衝突
                company = ([('company_id', 'in', [template.company_id.id, False])]
                           if template.company_id else [])
                others = self.sudo().search([
                    ('id', '!=', template.id), ('is_default', '=', True), ('user_id', '=', False),
                    ('note_type', 'in', [note_type, 'all']),
                ] + company)
                if others:
                    raise ValidationError(_(
                        'There is already a default template for this type: %s', others[0].name))

    @api.model
    def _get_default(self, note_type, company=None):
        company = company or self.env.company
        return self.search([
            ('is_default', '=', True), ('user_id', '=', False),
            ('note_type', 'in', [note_type or 'note', 'all']),
            ('company_id', 'in', [company.id, False]),
        ], order='company_id, sequence, id', limit=1)

    # ===== 套用 =====
    def _placeholder_values(self, note):
        """佔位符的值：來自會議記錄關聯的行事曆活動與客戶公司"""
        events = note.calendar_event_ids.sudo()
        first = events[:1]
        values = {
            'meeting_name': first.name or '',
            'date': format_date(self.env, first.start) if first.start else '',
            'attendees': ', '.join(events.partner_ids.mapped('name')),
            'customers': ', '.join(note.customer_partner_ids.mapped('name'))
            if 'customer_partner_ids' in note._fields else '',
        }
        return values

    def _render(self, note):
        """把範本內容的佔位符換成實際值（值會跳脫，不會被當成 HTML）"""
        self.ensure_one()
        body = str(self.body or '')
        values = self._placeholder_values(note)
        for key, tokens in PLACEHOLDERS.items():
            for token in tokens:
                body = body.replace(token, str(escape(values.get(key) or '')))
        return Markup(body)

    @api.model
    def _plain(self, html):
        return ' '.join(html2plaintext(str(html or '')).split())

    def _apply_to(self, note):
        """把範本內容放進筆記：空白就直接帶入；已有內容就接在後面。

        回傳 True 表示是接在後面（呼叫端可提示使用者）。
        「已有內容」排除剛好等於某個範本原樣的情況（使用者只是換範本，還沒寫東西）。
        """
        self.ensure_one()
        rendered = self._render(note)
        memo = note.memo
        if is_html_empty(memo) or self._is_untouched_template(note):
            note.memo = rendered
            return False
        note.memo = Markup('%s<hr/>%s') % (Markup(memo), rendered)
        return True

    def _is_untouched_template(self, note):
        plain = self._plain(note.memo)
        if not plain:
            return True
        candidates = self.search([('note_type', 'in', [note.note_type or 'note', 'all'])])
        return any(plain == self._plain(t._render(note)) for t in candidates)
