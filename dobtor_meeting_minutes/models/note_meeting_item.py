# -*- coding: utf-8 -*-
"""會議記錄的「追蹤事項」與「會議事項」（AI 客服／專案助理 P0，B 線；設計見 docs/MEETING_ITEMS.md）。

- 追蹤事項：這個客戶（會議記錄的客戶公司）或專案進行中的提報與待辦，每次打開即時查詢，不複製文字；
  另列「上次會議後已結案」。會中可直接結案、延後（改期限）、改派（改負責人）、變更狀態（提報）：
  寫回該筆，並在該筆留言「於 YYYY-MM-DD 會議（記錄標題）確認」，同時把這份會議記錄加入它的參考資料。
- 會議事項（note.meeting.item）：獨立於內文的清單，不受「套用 AI 摘要取代整頁」影響。
  每項連到一筆提報或待辦、標示是否客戶可見；產生客戶版與內部版兩張表。
  寄出簽核時凍結成快照（之後的狀態變化反映在下次會議的追蹤事項）；重設草稿回到即時。

本模組不認得「提報」：編號、類型、狀態名稱等由 mail.activity 的 _compute_meeting_item_info
提供，議題模組的橋接（dobtor_meeting_minutes_helpdesk）覆寫；專案條件由
dobtor_meeting_minutes_project 覆寫 _meeting_tracking_domains。
"""
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import _, api, fields, models, Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.osv import expression

ITEM_KINDS = [
    ('report', 'Report'),
    ('todo', 'To-do'),
]
# 追蹤事項一次最多列幾筆（依期限排序；超過時顯示還有幾筆沒列）
TRACKING_LIMIT = 200
# 沒有上一份會議記錄時，「已結案」往回看幾天
RECENT_CLOSED_DAYS = 14
# 會中可做的更新（依每列計算，見 _meeting_allowed_modes）
MEETING_MODES = ('close', 'postpone', 'reassign', 'change_state')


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
    # 限定聯絡人的提報：一律不能進客戶版事項表
    meeting_item_restricted = fields.Boolean(string='Restricted to Contacts', compute='_compute_meeting_item_info')
    meeting_item_closed_on = fields.Date(string='Closed On', compute='_compute_meeting_item_info')

    # ===== 追蹤事項列上哪些按鈕可按（context meeting_note_id；依每列計算）=====
    meeting_can_close = fields.Boolean(compute='_compute_meeting_can')
    meeting_can_postpone = fields.Boolean(compute='_compute_meeting_can')
    meeting_can_reassign = fields.Boolean(compute='_compute_meeting_can')
    meeting_can_change_state = fields.Boolean(compute='_compute_meeting_can')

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
            act.meeting_item_restricted = False
            closed = act.done_date or act.cancel_date or (act.write_date if act.merged_into_id else False)
            act.meeting_item_closed_on = fields.Datetime.context_timestamp(act, closed).date() if closed else False

    @api.depends_context('meeting_note_id', 'uid')
    def _compute_meeting_can(self):
        note = self.env['note.note'].browse(self.env.context.get('meeting_note_id') or []).exists()
        for act in self:
            modes = act._meeting_allowed_modes(note) if note else set()
            act.meeting_can_close = 'close' in modes
            act.meeting_can_postpone = 'postpone' in modes
            act.meeting_can_reassign = 'reassign' in modes
            act.meeting_can_change_state = 'change_state' in modes

    def _meeting_allowed_modes(self, note):
        """會中可以對這一筆做哪些更新。

        會議記錄擁有者（內部使用者，或管理者）在草稿時可更新追蹤事項裡的一般待辦：結案、延後、改派
        （以 sudo 執行，會議確認留言是稽核紀錄）。寄出簽核（鎖定）後全部不可，改用一般流程。
        提報由議題橋接覆寫：不能延後（期限由 SLA 決定），可變更狀態，仍照議題核心的負責人規則。
        """
        self.ensure_one()
        if (note.note_type != 'meeting' or note.is_locked or not note.can_edit_meeting
                or self.env.user.share or not self.active):
            return set()
        if self.meeting_item_kind == 'report':
            return set()
        return {'close', 'postpone', 'reassign'}

    def _meeting_check_mode(self, note, mode):
        self.ensure_one()
        if mode not in self._meeting_allowed_modes(note):
            raise AccessError(_('You cannot do this to "%(item)s" in this meeting.',
                                item=self.summary or self.activity_type_id.name or self.id))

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
        """結案／變更狀態：開既有的完成／狀態視窗；延後／改派：開會議的確認視窗（可附說明）。"""
        self.ensure_one()
        note = self._meeting_note_from_context()
        mode = self.env.context.get('meeting_item_mode') or 'close'
        self._meeting_check_mode(note, mode)
        if mode in ('close', 'change_state'):
            action = (self._meeting_item_close_action(note) if mode == 'close'
                      else self._meeting_item_state_action(note))
            if not action:
                raise UserError(_('This item cannot be updated here.'))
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
        """結案：開既有完成精靈（含工時登記），帶 meeting_confirm_note_id；完成時才留會議確認紀錄
        （見 _action_done）。提報由議題橋接改開提報的結案視窗。"""
        self.ensure_one()
        action = self.action_done_wizard()
        action['context'] = dict(action.get('context') or {}, meeting_confirm_note_id=note.id)
        return action

    def _meeting_item_state_action(self, note):
        """變更狀態（提報才有，議題橋接覆寫）。"""
        return None

    def _action_done(self, feedback=False, attachment_ids=None):
        note_id = self.env.context.get('meeting_confirm_note_id')
        note = self.env['note.note'].browse(note_id or []).exists()
        todos = self.filtered(lambda a: a.meeting_item_kind != 'report') if note else self.browse()
        if not todos:
            return super()._action_done(feedback=feedback, attachment_ids=attachment_ids)
        # 會中結案（一般待辦）：會議記錄擁有者不一定是負責人 → 允許的話以 sudo 完成，確認留言是稽核紀錄
        elevate = todos == self and all('close' in act._meeting_allowed_modes(note) for act in todos)
        target = self.sudo() if elevate else self
        res = super(MailActivity, target)._action_done(feedback=feedback, attachment_ids=attachment_ids)
        for act in todos:
            act._meeting_item_confirmed(note, _('closed'), feedback)
        return res

    def _meeting_item_postpone(self, deadline):
        self.ensure_one()
        # 一般待辦的截止日原本只有建立者能改；會中入口已由 _meeting_allowed_modes 把關，以 sudo 寫入
        self.sudo().write({'date_deadline': deadline})

    def _meeting_item_reassign(self, user):
        self.ensure_one()
        # 與「領取」相同的放行旗標；write 會留指派歷史並通知新負責人（sudo 保留目前使用者為操作者）
        self.sudo().with_context(allow_user_change=True).write({'user_id': user.id})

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
             'Defaults on for customer-facing reports; turn it on for to-dos that need the customer. '
             'Reports restricted to their contacts can never be listed.')
    customer_locked = fields.Boolean(
        string='Restricted to Contacts', compute='_compute_customer_locked',
        help='The report is restricted to its contacts, so it is never listed in the customer version.')

    # ===== 顯示（快照後讀快照，否則即時讀提報／待辦）=====
    display_ref = fields.Char(string='No.', compute='_compute_display')
    display_summary = fields.Char(string='Item', compute='_compute_display')
    display_customer_summary = fields.Char(string='Item for Customer', compute='_compute_display')
    display_user = fields.Char(string='Assignee', compute='_compute_display')
    display_deadline = fields.Date(string='Deadline', compute='_compute_display')
    display_state = fields.Char(string='Status', compute='_compute_display')
    display_customer_state = fields.Char(string='Status for Customer', compute='_compute_display')
    # 事項屬於哪家客戶公司（多家公司與會時，客戶版依收件人公司分開）
    display_partner_id = fields.Many2one('res.partner', string='Customer Company', compute='_compute_display')

    # ===== 快照（寄出簽核時凍結）=====
    snapshot_taken = fields.Boolean(string='Frozen', readonly=True, copy=False)
    snapshot_ref = fields.Char(readonly=True, copy=False)
    snapshot_summary = fields.Char(readonly=True, copy=False)
    snapshot_customer_summary = fields.Char(readonly=True, copy=False)
    snapshot_user = fields.Char(readonly=True, copy=False)
    snapshot_deadline = fields.Date(readonly=True, copy=False)
    snapshot_state = fields.Char(readonly=True, copy=False)
    snapshot_customer_state = fields.Char(readonly=True, copy=False)
    snapshot_partner_id = fields.Many2one('res.partner', readonly=True, copy=False, ondelete='set null')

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
            act = item.activity_id.sudo()
            item.customer_visible = bool(act.meeting_item_external and not act.meeting_item_restricted)

    @api.depends('activity_id')
    def _compute_customer_locked(self):
        for item in self:
            item.customer_locked = bool(item.activity_id.sudo().meeting_item_restricted)

    @api.constrains('customer_visible', 'activity_id')
    def _check_customer_visible_restricted(self):
        for item in self:
            if item.customer_visible and item.activity_id.sudo().meeting_item_restricted:
                raise ValidationError(_('"%(item)s" is restricted to its contacts and cannot be listed in '
                                        'the customer version.', item=item.display_summary or item.id))

    def _customer_eligible(self):
        """目前能不能進客戶版：勾了客戶可見，且（未凍結時）提報仍是對外、沒有限定聯絡人。"""
        self.ensure_one()
        if not self.customer_visible:
            return False
        if self.snapshot_taken or not self.activity_id:
            return True
        act = self.activity_id.sudo().with_context(active_test=False)
        return not (act.meeting_item_restricted
                    or (act.meeting_item_kind == 'report' and not act.meeting_item_external))

    @api.depends('activity_id', 'activity_id.summary', 'activity_id.user_id', 'activity_id.date_deadline',
                 'activity_id.active', 'snapshot_taken', 'snapshot_ref', 'snapshot_summary',
                 'snapshot_customer_summary', 'snapshot_user', 'snapshot_deadline', 'snapshot_state',
                 'snapshot_customer_state', 'snapshot_partner_id', 'activity_id.partner_id')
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
                item.display_partner_id = item.snapshot_partner_id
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
            item.display_partner_id = act.partner_id.commercial_partner_id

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
                'snapshot_partner_id': item.display_partner_id.id,
            })

    def _clear_snapshot(self):
        # 提報／待辦已被刪除的列沒有即時資料可讀 → 保留快照
        self.filtered('activity_id').with_context(meeting_item_snapshot=True).write({
            'snapshot_taken': False, 'snapshot_ref': False, 'snapshot_summary': False,
            'snapshot_customer_summary': False, 'snapshot_user': False, 'snapshot_deadline': False,
            'snapshot_state': False, 'snapshot_customer_state': False, 'snapshot_partner_id': False,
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
    meeting_tracking_more = fields.Integer(string='Items Not Listed', compute='_compute_meeting_tracking')
    # 追蹤事項每列可做哪些更新（列上按鈕用 parent.* 判斷顯示；依每列計算，不是整張表一個開關）
    meeting_tracking_close_ids = fields.Many2many('mail.activity', compute='_compute_meeting_tracking')
    meeting_tracking_postpone_ids = fields.Many2many('mail.activity', compute='_compute_meeting_tracking')
    meeting_tracking_reassign_ids = fields.Many2many('mail.activity', compute='_compute_meeting_tracking')
    meeting_tracking_state_ids = fields.Many2many('mail.activity', compute='_compute_meeting_tracking')
    meeting_recent_closed_activity_ids = fields.Many2many(
        'mail.activity', string='Closed Since Last Meeting', compute='_compute_meeting_tracking',
        context={'active_test': False},
        help='Reports and to-dos of this customer or project closed, cancelled or merged since the '
             'previous meeting minutes (or in the last 14 days).')
    meeting_item_ids = fields.One2many('note.meeting.item', 'note_id', string='Meeting Items', copy=False)
    meeting_items_customer_html = fields.Html(
        string='Customer Version', compute='_compute_meeting_items_html', sanitize=False)
    meeting_items_internal_html = fields.Html(
        string='Internal Version', compute='_compute_meeting_items_html', sanitize=False)
    meeting_items_to_exclude = fields.Char(
        string='Leaving the Customer Version', compute='_compute_meeting_items_html',
        help='Items marked customer visible whose report is no longer customer-facing: '
             'they are removed from the customer version when sending for signature.')

    # ===== 追蹤事項 =====
    def _meeting_tracking_domains(self):
        """「這個客戶或專案」的條件（各條件 OR）；專案橋接追加專案條件。"""
        self.ensure_one()
        customers = self.customer_partner_ids._origin.commercial_partner_id
        return [[('partner_id', 'child_of', customers.ids)]] if customers else []

    def _meeting_tracking_type_domain(self):
        """只列安排動作是「待辦」的（議題橋接加上提報）。"""
        todo = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        return [('activity_type_id', '=', todo.id if todo else False)]

    def _meeting_tracking_exclude_domain(self):
        """不列的：AI 草稿（議題核心有 helpdesk_draft 時）；議題橋接再排除提報底下的工作待辦。"""
        if 'helpdesk_draft' in self.env['mail.activity']._fields:
            return [('helpdesk_draft', '=', False)]
        return []

    def _meeting_tracking_scope_domain(self):
        return expression.AND([self._meeting_tracking_type_domain(), self._meeting_tracking_exclude_domain()])

    def _meeting_previous_domains(self):
        """「同客戶或專案」的上一份會議記錄條件（各條件 OR）；專案橋接追加專案。"""
        self.ensure_one()
        customers = self.customer_partner_ids._origin
        return [[('customer_partner_ids', 'in', customers.ids)]] if customers else []

    def _meeting_previous_since(self):
        """上一份會議記錄（同客戶或專案、會議時間在這份之前）的會議時間；沒有就 14 天前。"""
        self.ensure_one()
        mine = self._meeting_start()
        domains = self._meeting_previous_domains()
        if domains and self._origin.id:
            notes = self.search(expression.AND([
                [('note_type', '=', 'meeting'), ('id', '!=', self._origin.id)], expression.OR(domains),
            ]), order='id desc', limit=50)
            starts = [start for start in (n._meeting_start() for n in notes) if start < mine]
            if starts:
                return max(starts)
        return fields.Datetime.now() - timedelta(days=RECENT_CLOSED_DAYS)

    def _meeting_start(self):
        starts = self.sudo().calendar_event_ids.filtered('start').mapped('start')
        return min(starts) if starts else (self.create_date or fields.Datetime.now())

    @api.depends('note_type', 'customer_partner_ids', 'calendar_event_ids')
    @api.depends_context('uid')
    def _compute_meeting_tracking(self):
        Activity = self.env['mail.activity']
        for note in self:
            acts = closed = Activity
            more = 0
            domains = note._meeting_tracking_domains() if note.note_type == 'meeting' else []
            if domains:
                base = expression.AND([expression.OR(domains), note._meeting_tracking_scope_domain()])
                open_domain = expression.AND([[('active', '=', True)], base])
                acts = Activity.search(open_domain, order='date_deadline, id', limit=TRACKING_LIMIT)
                if len(acts) == TRACKING_LIMIT:
                    more = Activity.search_count(open_domain) - TRACKING_LIMIT
                since = note._meeting_previous_since()
                closed = Activity.with_context(active_test=False).search(expression.AND([base, [
                    ('active', '=', False),
                    '|', '|',
                    '&', ('activity_status', '=', 'done'), ('done_date', '>=', since),
                    '&', ('activity_status', '=', 'cancelled'), ('cancel_date', '>=', since),
                    '&', ('activity_status', '=', 'merged'), ('write_date', '>=', since),
                ]]), order='write_date desc, id desc', limit=TRACKING_LIMIT)
            note.meeting_tracking_activity_ids = acts
            note.meeting_tracking_count = len(acts)
            origin = note._origin
            modes = {act: (act._meeting_allowed_modes(origin) if origin.id else set()) for act in acts}
            note.meeting_tracking_close_ids = acts.filtered(lambda a: 'close' in modes[a])
            note.meeting_tracking_postpone_ids = acts.filtered(lambda a: 'postpone' in modes[a])
            note.meeting_tracking_reassign_ids = acts.filtered(lambda a: 'reassign' in modes[a])
            note.meeting_tracking_state_ids = acts.filtered(lambda a: 'change_state' in modes[a])
            note.meeting_tracking_more = more
            note.meeting_recent_closed_activity_ids = closed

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

    # ----- 客戶版：多家公司依收件人分開 -----
    def _meeting_customer_companies(self):
        return self.sudo().customer_partner_ids.commercial_partner_id

    def _meeting_company_filter(self, company, partner):
        """多家外部公司與會時：給 partner（收件人）看的只有他公司的＋不屬於任何公司的；
        partner=None（共用的 PDF）只有不屬於任何公司的。單一公司照舊全列。"""
        if len(self._meeting_customer_companies()) <= 1:
            return True
        if not company:
            return True
        return bool(partner) and company == partner.commercial_partner_id

    def _meeting_item_rows(self, audience='internal', partner=None):
        """事項表的列：customer＝只列能進客戶版的（對外提報、需要客戶配合的），用客戶看的標題與狀態。"""
        self.ensure_one()
        items = self.sudo().meeting_item_ids
        if audience == 'customer':
            items = items.filtered(lambda i: i._customer_eligible()
                                   and self._meeting_company_filter(i.display_partner_id, partner))
        return [item._meeting_row(audience) for item in items]

    def _meeting_items_customer(self, partner=None):
        """客戶版：{'rows': 列, 'split': 共用版（沒指定收件人）有沒有依收件公司另寄而沒列出的}。"""
        self.ensure_one()
        rows = self._meeting_item_rows('customer', partner)
        split = False
        if not partner:
            everything = [i for i in self.sudo().meeting_item_ids if i._customer_eligible()]
            split = len(everything) > len(rows)
        return {'rows': rows, 'split': split}

    def _meeting_items_table(self, audience='internal', partner=None, title=None):
        self.ensure_one()
        data = (self._meeting_items_customer(partner) if audience == 'customer'
                else {'rows': self._meeting_item_rows(audience), 'split': False})
        if not data['rows'] and not data['split']:
            return Markup('')
        return self.env['ir.qweb']._render('dobtor_meeting_minutes.meeting_items_table', {
            'rows': data['rows'], 'audience': audience, 'split': data['split'], 'title': title,
        })

    def _meeting_legacy_activities(self, partner=None):
        """PDF「待辦事項」段落：只列客戶可見的（對外、未限定聯絡人的提報），不列內部待辦、
        不重複會議事項；已寄出簽核（有快照）的不列（以快照的事項表為準）。"""
        self.ensure_one()
        note = self.sudo()
        Activity = self.env['mail.activity']
        if note.meeting_item_ids.filtered('snapshot_taken'):
            return Activity
        return note.note_activity_ids.filtered(
            lambda a: a.active and a.meeting_item_external and not a.meeting_item_restricted
            and self._meeting_company_filter(a.partner_id.commercial_partner_id, partner)
        ) - note.meeting_item_ids.activity_id

    def _meeting_items_recheck(self):
        """寄出前重新比對：已經不是對外（客戶不可見、改內部、改限定聯絡人）的提報從客戶版排除。"""
        self.ensure_one()
        excluded = self.meeting_item_ids.filtered(
            lambda i: i.customer_visible and i.activity_id and not i._customer_eligible())
        if excluded:
            excluded.write({'customer_visible': False})
        return excluded

    @api.depends('meeting_item_ids', 'meeting_item_ids.customer_visible', 'meeting_item_ids.display_state')
    def _compute_meeting_items_html(self):
        for note in self:
            if note.note_type != 'meeting' or not note._origin.id:
                note.meeting_items_customer_html = False
                note.meeting_items_internal_html = False
                note.meeting_items_to_exclude = False
                continue
            origin = note._origin
            companies = origin._meeting_customer_companies()
            if len(companies) > 1:
                # 多家公司：每家各一張（就是寄給該公司簽核人的那張）
                customer = Markup('').join(
                    origin._meeting_items_table('customer', partner=company, title=company.display_name)
                    for company in companies)
            else:
                customer = origin._meeting_items_table('customer')
            note.meeting_items_customer_html = customer or False
            note.meeting_items_internal_html = origin._meeting_items_table('internal') or False
            leaving = origin.sudo().meeting_item_ids.filtered(
                lambda i: i.customer_visible and i.activity_id and not i._customer_eligible())
            note.meeting_items_to_exclude = ', '.join(i.display_summary or '' for i in leaving) or False

    def _meeting_date_str(self):
        """會議日期：已開始的行事曆事件中最近的一場（使用者時區）；沒有就用今天。"""
        self.ensure_one()
        now = fields.Datetime.now()
        starts = [s for s in self.sudo().calendar_event_ids.filtered('start').mapped('start') if s <= now]
        if starts:
            day = fields.Datetime.context_timestamp(self, max(starts)).date()
        else:
            day = fields.Date.context_today(self)
        return fields.Date.to_string(day)
