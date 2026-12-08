# -*- coding: utf-8 -*-
"""會議記錄的「追蹤事項」與「會議事項」（AI 客服／專案助理 P0，B 線；設計見 docs/MEETING_ITEMS.md）。

- 追蹤事項：這個客戶（會議記錄的客戶公司）或專案進行中的提報與待辦，每次打開即時查詢，不複製文字。
  會中可直接結案、延後（改期限）、改派（改負責人）：寫回該筆，並在該筆留言
  「於 YYYY-MM-DD 會議（記錄標題）確認」，同時把這份會議記錄加入它的參考資料（note_ids）。
- 會議事項（note.meeting.item）：獨立於內文的清單，不受「套用 AI 摘要取代整頁」影響。
  每項連到一筆提報或待辦、標示是否客戶可見；產生客戶版與內部版兩張表。
  寄出簽核時凍結成快照（之後的狀態變化反映在下次會議的追蹤事項）；重設草稿回到即時。

本模組不認得「提報」：編號、類型、狀態名稱等由 mail.activity 的 _compute_meeting_item_info
提供，議題模組的橋接（dobtor_meeting_minutes_helpdesk）覆寫；專案條件由
dobtor_meeting_minutes_project 覆寫 _meeting_tracking_domains。
"""
from markupsafe import Markup, escape

from odoo import _, api, fields, models, Command
from odoo.exceptions import AccessError, UserError
from odoo.osv import expression

ITEM_KINDS = [
    ('report', 'Report'),
    ('todo', 'To-do'),
]
# 追蹤事項一次最多列幾筆（依期限排序；太多時請到待辦中心看）
TRACKING_LIMIT = 200


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    # ===== 會議事項顯示用（非儲存；議題橋接覆寫 _compute_meeting_item_info）=====
    meeting_item_ref = fields.Char(string='No.', compute='_compute_meeting_item_info')
    meeting_item_kind = fields.Selection(ITEM_KINDS, string='Kind', compute='_compute_meeting_item_info')
    meeting_item_state = fields.Char(string='Item Status', compute='_compute_meeting_item_info')
    meeting_item_customer_state = fields.Char(string='Status for Customer', compute='_compute_meeting_item_info')
    meeting_item_customer_title = fields.Char(string='Title for Customer', compute='_compute_meeting_item_info')
    # 對外（客戶看得到）的提報：加進會議事項時預設「客戶可見」
    meeting_item_external = fields.Boolean(string='Customer Facing', compute='_compute_meeting_item_info')

    def _compute_meeting_item_info(self):
        labels = dict(self._fields['activity_status']._description_selection(self.env))
        today = fields.Date.context_today(self)
        for act in self:
            if not act.activity_status or act.activity_status == 'active':
                state = _('Overdue') if act.date_deadline and act.date_deadline < today else _('Ongoing')
            else:
                state = labels.get(act.activity_status) or ''
            act.meeting_item_ref = False
            act.meeting_item_kind = 'todo'
            act.meeting_item_state = state
            act.meeting_item_customer_state = state
            act.meeting_item_customer_title = act.summary or act.activity_type_id.name or ''
            act.meeting_item_external = False

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        # 會議記錄「會議事項」分頁的「建立提報／待辦」：建好的那筆直接加入會議事項
        note_id = self.env.context.get('meeting_item_note_id')
        if note_id:
            note = self.env['note.note'].browse(note_id).exists()
            created = activities.filtered(lambda a: note in a.note_ids)
            if note and created:
                note._meeting_item_add(created)
        return activities

    # ===== 追蹤事項列上的按鈕 =====
    def _meeting_note_from_context(self):
        note = self.env['note.note'].browse(self.env.context.get('meeting_note_id') or []).exists()
        if not note:
            raise UserError(_('Open this from the meeting minutes.'))
        return note

    def action_meeting_item_update(self):
        """結案／延後／改派：開確認視窗（可附說明）。"""
        self.ensure_one()
        note = self._meeting_note_from_context()
        mode = self.env.context.get('meeting_item_mode') or 'close'
        if mode == 'close':
            note._meeting_check_editable()
            action = self._meeting_item_close_action(note)
            if action:
                return action
        names = dict(self.env['note.meeting.item.update.wizard']._fields['mode']._description_selection(self.env))
        return {
            'type': 'ir.actions.act_window',
            'name': names.get(mode, _('Update')),
            'res_model': 'note.meeting.item.update.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'meeting_note_id': note.id,
                'meeting_activity_id': self.id,
                'meeting_item_mode': mode,
            },
        }

    def action_meeting_item_add(self):
        """把這筆追蹤事項加入這份會議記錄的會議事項。"""
        self.ensure_one()
        self._meeting_note_from_context()._meeting_item_add(self)
        return True

    # ===== 會中更新（議題橋接可覆寫個別動作）=====
    def _meeting_item_close_action(self, note):
        """結案要走自己的流程時（例：提報要填原因與處理方式）回傳那個視窗；None＝用會議的確認視窗。
        自己的流程完成時要呼叫 _meeting_item_confirmed 留下會議確認紀錄。"""
        return None

    def _meeting_item_close(self, comment=False):
        self.ensure_one()
        self._action_done(feedback=comment or False)

    def _meeting_item_postpone(self, deadline):
        self.ensure_one()
        self.write({'date_deadline': deadline})

    def _meeting_item_reassign(self, user):
        self.ensure_one()
        # 與「領取」相同的放行旗標；write 會留指派歷史並通知新負責人
        self.with_context(allow_user_change=True).write({'user_id': user.id})

    def _meeting_item_confirmed(self, note, change, comment=False):
        """在該筆留言「於 YYYY-MM-DD 會議（記錄標題）確認」，並把會議記錄加入參考資料。

        動作本身已照既有權限完成；留言與加參考資料是這次確認的紀錄，以 sudo 寫入
        （參考資料原本只限建立者／負責人修改，會議記錄者未必是），作者仍是目前使用者。
        """
        self.ensure_one()
        text = _('Confirmed at the meeting on %(date)s (%(title)s): %(change)s',
                 date=note._meeting_date_str(), title=note.name or _('Meeting Minutes'), change=change)
        body = Markup('<p>%s</p>') % text
        if comment:
            body += Markup('<p>%s</p>') % escape(comment)
        act = self.sudo().with_context(active_test=False)
        act.message_post(body=body, author_id=self.env.user.partner_id.id,
                         message_type='comment', subtype_xmlid='mail.mt_note')
        if note not in act.note_ids:
            act.write({'note_ids': [Command.link(note.id)]})


class NoteMeetingItem(models.Model):
    _name = 'note.meeting.item'
    _description = 'Meeting Item'
    _order = 'sequence, id'

    note_id = fields.Many2one('note.note', string='Meeting Minutes', required=True,
                              ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    # 提報／待辦被刪除時保留這一列（快照仍在）
    activity_id = fields.Many2one('mail.activity', string='Report / To-do', ondelete='set null',
                                  index='btree_not_null')
    kind = fields.Selection(ITEM_KINDS, string='Kind', compute='_compute_kind', store=True)
    customer_visible = fields.Boolean(
        string='Customer Visible', compute='_compute_customer_visible', store=True, readonly=False,
        help='Listed in the customer version (signature e-mail, PDF and portal). '
             'Defaults on for customer-facing reports; turn it on for to-dos that need the customer.')

    # ===== 顯示（快照後讀快照，否則即時讀提報／待辦）=====
    display_ref = fields.Char(string='No.', compute='_compute_display')
    display_summary = fields.Char(string='Item', compute='_compute_display')
    display_customer_summary = fields.Char(string='Item for Customer', compute='_compute_display')
    display_user = fields.Char(string='Assignee', compute='_compute_display')
    display_deadline = fields.Date(string='Deadline', compute='_compute_display')
    display_state = fields.Char(string='Status', compute='_compute_display')
    display_customer_state = fields.Char(string='Status for Customer', compute='_compute_display')

    # ===== 快照（寄出簽核時凍結）=====
    snapshot_taken = fields.Boolean(string='Frozen', readonly=True, copy=False)
    snapshot_ref = fields.Char(readonly=True, copy=False)
    snapshot_summary = fields.Char(readonly=True, copy=False)
    snapshot_customer_summary = fields.Char(readonly=True, copy=False)
    snapshot_user = fields.Char(readonly=True, copy=False)
    snapshot_deadline = fields.Date(readonly=True, copy=False)
    snapshot_state = fields.Char(readonly=True, copy=False)
    snapshot_customer_state = fields.Char(readonly=True, copy=False)

    _sql_constraints = [
        ('note_activity_uniq', 'unique(note_id, activity_id)',
         'This report or to-do is already in the meeting items.'),
    ]

    @api.depends('activity_id')
    def _compute_kind(self):
        for item in self:
            item.kind = item.activity_id.sudo().meeting_item_kind or 'todo'

    @api.depends('activity_id')
    def _compute_customer_visible(self):
        for item in self:
            item.customer_visible = bool(item.activity_id.sudo().meeting_item_external)

    @api.depends('activity_id', 'activity_id.summary', 'activity_id.user_id', 'activity_id.date_deadline',
                 'activity_id.active', 'snapshot_taken', 'snapshot_ref', 'snapshot_summary',
                 'snapshot_customer_summary', 'snapshot_user', 'snapshot_deadline', 'snapshot_state',
                 'snapshot_customer_state')
    def _compute_display(self):
        for item in self:
            if item.snapshot_taken:
                item.display_ref = item.snapshot_ref
                item.display_summary = item.snapshot_summary
                item.display_customer_summary = item.snapshot_customer_summary
                item.display_user = item.snapshot_user
                item.display_deadline = item.snapshot_deadline
                item.display_state = item.snapshot_state
                item.display_customer_state = item.snapshot_customer_state
                continue
            # 會議記錄者把它列進會議事項＝在這份會議記錄揭露；看得到會議記錄的人就看得到這幾欄
            act = item.activity_id.sudo().with_context(active_test=False)
            item.display_ref = act.meeting_item_ref or False
            item.display_summary = act.summary or act.activity_type_id.name or False
            item.display_customer_summary = act.meeting_item_customer_title or item.display_summary
            item.display_user = act.user_id.name or False
            item.display_deadline = act.date_deadline
            item.display_state = act.meeting_item_state or False
            item.display_customer_state = act.meeting_item_customer_state or False

    # ===== 寄出簽核後凍結 =====
    def _check_unlocked(self, notes):
        if self.env.context.get('meeting_item_snapshot'):
            return
        if any(note.is_locked for note in notes):
            raise UserError(_('Meeting items are frozen once the minutes are sent for signature. '
                              'Reset to draft to change them.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_unlocked(self.env['note.note'].browse(
            [vals['note_id'] for vals in vals_list if vals.get('note_id')]))
        return super().create(vals_list)

    def write(self, vals):
        notes = self.note_id
        if vals.get('note_id'):
            notes |= self.env['note.note'].browse(vals['note_id'])
        self._check_unlocked(notes)
        return super().write(vals)

    def unlink(self):
        self._check_unlocked(self.note_id)
        return super().unlink()

    def _take_snapshot(self):
        for item in self:
            item.with_context(meeting_item_snapshot=True).write({
                'snapshot_taken': True,
                'snapshot_ref': item.display_ref,
                'snapshot_summary': item.display_summary,
                'snapshot_customer_summary': item.display_customer_summary,
                'snapshot_user': item.display_user,
                'snapshot_deadline': item.display_deadline,
                'snapshot_state': item.display_state,
                'snapshot_customer_state': item.display_customer_state,
            })

    def _clear_snapshot(self):
        self.with_context(meeting_item_snapshot=True).write({
            'snapshot_taken': False, 'snapshot_ref': False, 'snapshot_summary': False,
            'snapshot_customer_summary': False, 'snapshot_user': False, 'snapshot_deadline': False,
            'snapshot_state': False, 'snapshot_customer_state': False,
        })

    def _meeting_row(self, audience):
        self.ensure_one()
        customer = audience == 'customer'
        return {
            'ref': self.display_ref or '',
            'summary': (self.display_customer_summary if customer else self.display_summary) or '',
            'user': self.display_user or '',
            'deadline': fields.Date.to_string(self.display_deadline) if self.display_deadline else '',
            'state': (self.display_customer_state if customer else self.display_state) or '',
            'kind': dict(self._fields['kind']._description_selection(self.env)).get(self.kind, ''),
            'customer_visible': self.customer_visible,
        }


class NoteNote(models.Model):
    _inherit = 'note.note'

    meeting_tracking_activity_ids = fields.Many2many(
        'mail.activity', string='Tracking Items', compute='_compute_meeting_tracking',
        help='Open reports and to-dos of this customer or project, read live every time.')
    meeting_tracking_count = fields.Integer(string='Tracking Item Count', compute='_compute_meeting_tracking')
    meeting_item_ids = fields.One2many('note.meeting.item', 'note_id', string='Meeting Items', copy=False)
    meeting_items_customer_html = fields.Html(
        string='Customer Version', compute='_compute_meeting_items_html', sanitize=False)
    meeting_items_internal_html = fields.Html(
        string='Internal Version', compute='_compute_meeting_items_html', sanitize=False)

    # ===== 追蹤事項 =====
    def _meeting_tracking_domains(self):
        """「這個客戶或專案」的條件（各條件 OR）；專案橋接追加專案條件。"""
        self.ensure_one()
        customers = self.customer_partner_ids._origin.commercial_partner_id
        return [[('partner_id', 'child_of', customers.ids)]] if customers else []

    @api.depends('note_type', 'customer_partner_ids')
    def _compute_meeting_tracking(self):
        Activity = self.env['mail.activity']
        for note in self:
            acts = Activity
            if note.note_type == 'meeting':
                domains = note._meeting_tracking_domains()
                if domains:
                    acts = Activity.search(
                        expression.AND([[('active', '=', True)], expression.OR(domains)]),
                        order='date_deadline, id', limit=TRACKING_LIMIT)
            note.meeting_tracking_activity_ids = acts
            note.meeting_tracking_count = len(acts)

    # ===== 會議事項 =====
    def _meeting_check_editable(self):
        for note in self:
            if note.note_type != 'meeting':
                raise UserError(_('Only meeting minutes have meeting items.'))
            if not note.can_edit_meeting:
                raise AccessError(_('Only the owner of the meeting minutes can do this.'))

    def _meeting_item_add(self, activities):
        self.ensure_one()
        self._meeting_check_editable()
        new = activities - self.meeting_item_ids.activity_id
        if new:
            self.env['note.meeting.item'].create([{'note_id': self.id, 'activity_id': act.id} for act in new])
        return True

    def action_meeting_item_create(self):
        """建立新的提報／待辦（走既有「建立待辦」精靈），建好後加入會議事項。"""
        self.ensure_one()
        self._meeting_check_editable()
        if self.is_locked:
            raise UserError(_('Meeting items are frozen once the minutes are sent for signature. '
                              'Reset to draft to change them.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('New Report / To-do'),
            'res_model': 'mail.activity.create.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'default_note_id': self.id,
                'meeting_item_note_id': self.id,
                # 不把會議記錄當成待辦的目標文件：歸屬在精靈裡選（客戶、專案由橋接帶入）
                'active_model': False,
                'active_id': False,
                'active_ids': [],
            },
        }

    def _meeting_item_rows(self, audience='internal'):
        """事項表的列：customer＝只列客戶可見的（對外提報、需要客戶配合的），用客戶看的標題與狀態。"""
        self.ensure_one()
        items = self.sudo().meeting_item_ids
        if audience == 'customer':
            items = items.filtered('customer_visible')
        return [item._meeting_row(audience) for item in items]

    def _meeting_items_table(self, audience='internal'):
        self.ensure_one()
        rows = self._meeting_item_rows(audience)
        if not rows:
            return Markup('')
        return self.env['ir.qweb']._render('dobtor_meeting_minutes.meeting_items_table', {
            'rows': rows, 'audience': audience,
        })

    @api.depends('meeting_item_ids', 'meeting_item_ids.customer_visible', 'meeting_item_ids.display_state')
    def _compute_meeting_items_html(self):
        for note in self:
            if note.note_type != 'meeting' or not note._origin.id:
                note.meeting_items_customer_html = False
                note.meeting_items_internal_html = False
                continue
            origin = note._origin
            note.meeting_items_customer_html = origin._meeting_items_table('customer') or False
            note.meeting_items_internal_html = origin._meeting_items_table('internal') or False

    def _meeting_date_str(self):
        """會議日期（第一個行事曆事件的開始，使用者時區）；沒有行事曆用今天。"""
        self.ensure_one()
        starts = self.sudo().calendar_event_ids.filtered('start').mapped('start')
        if starts:
            day = fields.Datetime.context_timestamp(self, min(starts)).date()
        else:
            day = fields.Date.context_today(self)
        return fields.Date.to_string(day)
