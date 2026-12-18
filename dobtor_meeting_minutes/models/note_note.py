# -*- coding: utf-8 -*-

import base64
from datetime import timedelta
import logging
import uuid
import threading

from markupsafe import Markup, escape as html_escape

from odoo.tools import is_html_empty

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

from ..utils.constants import (
    TRANSCRIPT_STATE_SELECTION,
)

_logger = logging.getLogger(__name__)


class NoteNote(models.Model):
    """會議記錄擴展

    在 note.note 基礎上新增會議記錄功能，包含：
    - 錄音與逐字稿（STT + 說話者辨識）
    - 簽名流程（Portal 多方簽名）
    - PDF 報告

    portal.mixin 已由本模組的 note_note_base.py 混入，
    此處不重複混入以避免 Many2many 欄位衝突。
    """
    _inherit = 'note.note'

    # ===== 多公司隔離 =====
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        default=lambda self: self.env.company,
        index=True,
        help='Company that owns this meeting minutes. '
             'Transcribe/summary workers read settings from this company '
             'instead of the executing user\'s company (important for cron).',
    )

    # ===== 日曆事件關聯欄位 =====
    calendar_event_ids = fields.Many2many(
        'calendar.event',
        'calendar_event_note_rel',
        'note_id',
        'event_id',
        string='Calendar Events',
        help='Calendar events linked to this note',
    )
    calendar_event_count = fields.Integer(
        string='Event Count',
        compute='_compute_calendar_event_count',
    )

    # ===== 會議記錄類型 =====
    note_type = fields.Selection(
        selection_add=[('meeting', 'Meeting Minutes')],
        ondelete={'meeting': 'set default'},
    )

    # ===== 狀態 =====
    state = fields.Selection([
        ('draft', 'Draft'),
        ('sent', 'Sent'),
        ('partial', 'Partially Signed'),
        ('signed', 'Fully Signed'),
    ], string='Status', default='draft', tracking=True)

    # ===== 鎖定狀態 =====
    is_locked = fields.Boolean(
        string='Locked',
        compute='_compute_is_locked',
        store=True,
        help='Meeting minutes is locked after being sent for signature',
    )

    # ===== 可見範圍（僅會議記錄適用；個人筆記永遠只有本人可見） =====
    # 記錄規則見 security/security.xml「會議記錄可見範圍」區段：
    #   public  → 所有內部使用者可「檢視」
    #   invited → 只有行事曆與會者／簽署人可「檢視」
    # 兩者都只開放讀取。內容：擁有者、建立者、行事曆主辦人與參與者可編輯（can_edit_content）；
    # 擁有者、可見範圍、簽名者等設定與刪除仍限擁有者（與管理者）。
    meeting_visibility = fields.Selection([
        ('invited', 'Invitees Only'),
        ('public', 'Everyone'),
    ], string='Visibility', default='public', required=True, tracking=True,
        help='Who can view this meeting minutes besides its owner.\n'
             '- Invitees Only: attendees of the linked calendar events and required signers.\n'
             '- Everyone: all internal users.\n'
             'The content can be edited by the owner, the creator and the attendees of the linked '
             'calendar events, regardless of this setting.')
    can_edit_meeting = fields.Boolean(
        string='Can Edit',
        compute='_compute_can_edit_meeting',
        help='Technical: current user is the owner (or a manager) and may edit.',
    )
    can_edit_content = fields.Boolean(
        string='Can Edit Content',
        compute='_compute_can_edit_content',
        help='Technical: current user may edit the content: the owner, a manager, the creator, '
             'or the organizer or an attendee of a linked calendar event.',
    )

    # ===== 客戶公司（由行事曆與會者推導；可手動增刪） =====
    # 與會者往上取所屬公司（commercial partner；沒掛公司的個人即本人），
    # 排除自己公司（所有 res.company）與內部使用者。順序＝聯絡人預設排序，
    # 「第一個客戶」即清單第一個（橋接模組據此帶專案／商機）。
    # 與會者變動時重算（會蓋掉手動調整）。
    customer_partner_ids = fields.Many2many(
        'res.partner',
        'note_note_customer_partner_rel',
        'note_id',
        'partner_id',
        string='Customers',
        compute='_compute_customer_partner_ids',
        store=True,
        readonly=False,
        help='Customer companies of the calendar event attendees '
             '(your own companies and internal users are excluded). '
             'Recomputed when the attendees change; can be adjusted manually.',
    )

    # ===== 簽名者 =====
    signer_ids = fields.Many2many(
        'res.partner',
        'note_note_signer_rel',
        'note_id',
        'partner_id',
        string='Required Signers',
        help='Partners who must sign this meeting minutes',
    )

    # ===== 簽名記錄 =====
    signature_ids = fields.One2many(
        'note.signature',
        'note_id',
        string='Signatures',
    )
    signature_count = fields.Integer(
        string='Signature Count',
        compute='_compute_signature_count',
    )
    signed_count = fields.Integer(
        string='Signed Count',
        compute='_compute_signature_count',
    )
    all_signed = fields.Boolean(
        string='All Signed',
        compute='_compute_all_signed',
        store=True,
    )

    # ===== 可選擇的簽名者 =====
    available_signer_ids = fields.Many2many(
        'res.partner',
        string='Available Signers',
        compute='_compute_available_signer_ids',
        help='Partners who can be selected as signers (from calendar event attendees)',
    )

    # ===== 錄音與逐字稿 =====
    recording_ids = fields.One2many(
        'note.recording',
        'note_id',
        string='Recordings',
    )
    recording_count = fields.Integer(
        string='Recording Count',
        compute='_compute_recording_count',
    )
    transcript_ids = fields.One2many(
        'note.transcript.segment',
        'note_id',
        string='Transcript Segments',
    )
    transcript_html = fields.Html(
        string='Transcript (Formatted)',
        compute='_compute_transcript_html',
        store=False,
    )
    transcript_state = fields.Selection(
        selection=TRANSCRIPT_STATE_SELECTION,
        string='Transcript Status', default='none',
    )
    transcribed_count = fields.Integer(
        string='Transcribed Parts', compute='_compute_transcription_counts')
    transcribing_count = fields.Integer(
        string='Parts Being Transcribed', compute='_compute_transcription_counts')
    untranscribed_count = fields.Integer(
        string='Parts Not Transcribed', compute='_compute_transcription_counts',
        help='Uploaded but not transcribed yet, or failed.')
    unmapped_speaker_count = fields.Integer(
        string='Speakers Without a Name', compute='_compute_unmapped_speaker_count')
    last_transcript_error = fields.Text(
        string='Last Transcript Error',
        compute='_compute_last_transcript_error',
        help='Error summary from the most recent failed recording on this note.',
    )
    speaker_mapping_ids = fields.One2many(
        'note.speaker.mapping',
        'note_id',
        string='Speaker Mapping',
    )

    # ===== 預設範本 =====
    @api.model
    def _default_meeting_memo_template(self):
        """會議記錄預設章節範本（沒有任何預設範本時的後備內容）"""
        return (
            '<h3>議程</h3>'
            '<ul><li><br/></li></ul>'
            '<h3>討論事項</h3>'
            '<p><br/></p>'
            '<h3>決議事項</h3>'
            '<ul><li><br/></li></ul>'
            '<h3>待辦追蹤</h3>'
            '<ul><li><br/></li></ul>'
        )

    @api.onchange('note_type')
    def _onchange_note_type_memo(self):
        """切換為會議記錄且沒有範本可用時，帶入後備章節（有範本時由 template_id 處理）"""
        if self.note_type == 'meeting' and is_html_empty(self.memo) and not self.template_id:
            self.memo = self._default_meeting_memo_template()

    # ===== 計算方法 =====
    @api.depends('calendar_event_ids')
    def _compute_calendar_event_count(self):
        """計算關聯日曆事件數量"""
        for note in self:
            note.calendar_event_count = len(note.calendar_event_ids)

    @api.depends('recording_ids')
    def _compute_recording_count(self):
        """計算錄音數量"""
        for note in self:
            note.recording_count = len(note.recording_ids)

    @api.depends('recording_ids.state', 'recording_ids.error_message')
    def _compute_last_transcript_error(self):
        """取最新一筆 error 錄音的摘要訊息（用於表單顯示）"""
        for note in self:
            errored = note.recording_ids.filtered(lambda r: r.state == 'error' and r.error_message)
            if not errored:
                note.last_transcript_error = False
                continue
            latest = errored.sorted('id', reverse=True)[:1]
            note.last_transcript_error = latest.error_message

    def _recompute_transcript_state(self):
        """依所有錄音狀態重算 note 的 transcript_state

        支援 partial 狀態 — 多段錄音中有成功也有失敗時，不會被單次 error 覆寫成 error。
        """
        for note in self:
            recs = note.recording_ids
            if not recs:
                note.transcript_state = 'none'
                continue
            if any(r.state == 'processing' for r in recs):
                note.transcript_state = 'processing'
                continue
            dones = any(r.state == 'done' for r in recs)
            errors = any(r.state == 'error' for r in recs)
            uploaded = any(r.state == 'uploaded' for r in recs)
            # 有段落還沒轉完就不能叫「完成」，否則使用者會拿缺漏的逐字稿去做摘要
            if dones and (errors or uploaded):
                note.transcript_state = 'partial'
            elif errors:
                note.transcript_state = 'error'
            elif dones:
                note.transcript_state = 'done'
            else:
                note.transcript_state = 'none'

    # ===== 整場轉錄進度 =====
    @api.depends('recording_ids.state')
    def _compute_transcription_counts(self):
        for note in self:
            states = note.recording_ids.mapped('state')
            note.transcribed_count = states.count('done')
            note.transcribing_count = states.count('processing')
            note.untranscribed_count = len(states) - states.count('done') - states.count('processing')

    @api.depends('speaker_mapping_ids.partner_id', 'speaker_mapping_ids.display_name_override',
                 'transcript_ids.speaker_name')
    def _compute_unmapped_speaker_count(self):
        for note in self:
            note.unmapped_speaker_count = len({
                (seg.recording_id.id, seg.speaker_label) for seg in note.transcript_ids
                if seg.speaker_name == seg.speaker_label
            })

    def _is_recording_in_progress(self):
        """瀏覽器還在錄（後面還有段落會上傳）。超過 15 分鐘沒等到下一段就不再等。"""
        self.ensure_one()
        last = self.recording_ids.filtered('record_start').sorted('record_start')[-1:]
        return bool(last.more_expected and last.record_end
                    and last.record_end > fields.Datetime.now() - timedelta(minutes=15))

    def recording_session_finished(self):
        """瀏覽器：這場錄音停止、各段都上傳完了。"""
        self.ensure_one()
        self.check_access('write')
        self._check_meeting_owner()
        waiting = self.recording_ids.filtered('more_expected')
        if waiting:
            waiting.write({'more_expected': False})
            # 最後一段是空的（剛切完就停止）時，全部可能早已轉完 → 在這裡補發提醒
            self._recompute_transcript_state()
            self._notify_transcription_complete()
        return True

    def _transcription_progress(self):
        self.ensure_one()
        return {'progress_done': self.transcribed_count, 'progress_total': len(self.recording_ids)}

    def _notify_transcription_complete(self):
        """整場都轉完：提醒先補說話者和名詞對照，再產生摘要（不自動產生）。"""
        self.ensure_one()
        if self.transcript_state != 'done' or self._is_recording_in_progress():
            return False
        user = self.user_id or self.env.user
        note = self.with_context(lang=user.lang)
        self.env['bus.bus']._sendone(user.partner_id, 'simple_notification', {
            'title': note.env._('Transcript ready: %s', self.name or ''),
            'message': note.env._('Before generating the summary, fill in the speakers and the glossary '
                          'on the Transcript tab. The summary will be more accurate.'),
            'type': 'success',
            'sticky': True,
        })
        return True

    @api.depends('transcript_ids', 'transcript_ids.text',
                 'transcript_ids.speaker_name', 'transcript_ids.speaker_label',
                 'transcript_ids.time_start',
                 'speaker_mapping_ids.partner_id',
                 'speaker_mapping_ids.display_name_override')
    def _compute_transcript_html(self):
        """產生格式化逐字稿 HTML"""
        for note in self:
            if not note.transcript_ids:
                note.transcript_html = False
                continue

            lines = []
            current_speaker = None
            part_no = note._transcript_part_numbers()
            current_part = None
            for seg in note.transcript_ids.sorted('time_start'):
                if part_no and seg.recording_id != current_part:
                    current_part = seg.recording_id
                    current_speaker = None   # 各段說話者編號不互通，換段要重新標示
                    lines.append(
                        f'<div class="o_transcript_part text-muted small border-top mt-3 pt-2 mb-2">'
                        f'{html_escape(_("Part %s", part_no.get(seg.recording_id.id, "")))}</div>')
                time_str = seg._format_time(seg.time_start)
                name = html_escape(seg.speaker_name or seg.speaker_label or _('Unknown'))
                text = html_escape(seg.text or '')

                if name != current_speaker:
                    current_speaker = name
                    lines.append(
                        f'<div class="o_transcript_segment mb-2">'
                        f'<div class="o_transcript_speaker fw-bold text-primary">'
                        f'<span class="o_transcript_time text-muted me-2">[{time_str}]</span>'
                        f'{name}：'
                        f'</div>'
                        f'<div class="o_transcript_text ms-4">{text}</div>'
                        f'</div>'
                    )
                else:
                    lines.append(
                        f'<div class="o_transcript_segment mb-1">'
                        f'<div class="o_transcript_text ms-4">{text}</div>'
                        f'</div>'
                    )

            note.transcript_html = ''.join(lines)

    @api.depends('calendar_event_ids', 'calendar_event_ids.partner_ids')
    def _compute_available_signer_ids(self):
        """計算可選擇的簽名者（從關聯行事曆事件的參與者中取得）"""
        for note in self:
            partners = self.env['res.partner']
            for event in note.calendar_event_ids:
                partners |= event.partner_ids
            note.available_signer_ids = partners

    @api.depends('signature_ids', 'signature_ids.is_signed')
    def _compute_signature_count(self):
        """計算簽名數量"""
        for note in self:
            note.signature_count = len(note.signature_ids)
            note.signed_count = len(note.signature_ids.filtered('is_signed'))

    @api.depends('signature_ids.is_signed', 'signer_ids')
    def _compute_all_signed(self):
        """檢查是否全部簽名完成"""
        for note in self:
            if note.note_type != 'meeting' or not note.signer_ids:
                note.all_signed = False
            else:
                signed_partners = note.signature_ids.filtered('is_signed').mapped('partner_id')
                note.all_signed = all(
                    signer in signed_partners for signer in note.signer_ids
                )

    @api.depends('note_type', 'calendar_event_ids.partner_ids')
    def _compute_customer_partner_ids(self):
        """與會者 → 所屬公司（去重），排除自己公司與內部使用者"""
        Partner = self.env['res.partner']
        meetings = self.filtered(lambda n: n.note_type == 'meeting')
        (self - meetings).customer_partner_ids = Partner
        if not meetings:
            return
        own = self.env['res.company'].sudo().search([]).partner_id.commercial_partner_id
        internal = self.env['res.users'].sudo().with_context(active_test=False).search(
            [('share', '=', False)]).partner_id
        for note in meetings:
            # onchange 時關聯記錄是 NewId，與實際記錄比對前先取 _origin
            attendees = note.sudo().calendar_event_ids.partner_ids._origin - internal
            customers = attendees.commercial_partner_id - own
            note.customer_partner_ids = Partner.browse(customers.ids)

    @api.depends('user_id')
    @api.depends_context('uid')
    def _compute_can_edit_meeting(self):
        """擁有者或管理者：會議設定（擁有者、可見範圍、簽名者）、錄音、摘要等擁有者功能。
        內容編輯另見 can_edit_content。"""
        is_manager = self.env.su or self.env.user.has_group(
            'dobtor_mail_activity.group_activity_manager')
        for note in self:
            note.can_edit_meeting = (
                is_manager or not note.user_id or note.user_id == self.env.user
            )

    @api.depends('note_type', 'state')
    def _compute_is_locked(self):
        """計算是否鎖定（會議記錄寄出後鎖定）"""
        for note in self:
            note.is_locked = (
                note.note_type == 'meeting'
                and note.state in ('sent', 'partial', 'signed')
            )

    # ===== 日曆事件動作 =====
    def action_view_calendar_events(self):
        """查看關聯日曆事件"""
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': _('Related Events'),
            'res_model': 'calendar.event',
            'view_mode': 'calendar,list,form',
            'views': [(False, 'calendar'), (False, 'list'), (False, 'form')],
            'domain': [('id', 'in', self.calendar_event_ids.ids)],
            'context': {
                'default_note_ids': [(4, self.id)],
            },
        }
        if len(self.calendar_event_ids) == 1:
            action['view_mode'] = 'form'
            action['views'] = [(False, 'form')]
            action['res_id'] = self.calendar_event_ids.id
        return action

    def action_add_calendar_event(self):
        """新增日曆事件並關聯到此筆記"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Schedule Meeting'),
            'res_model': 'calendar.event',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': {
                'default_name': self.name or _('Meeting'),
                'default_note_ids': [(4, self.id)],
            },
        }

    # ===== CRUD 方法 =====
    @api.depends('note_type', 'user_id', 'create_uid', 'calendar_event_ids.user_id', 'calendar_event_ids.partner_ids')
    @api.depends_context('uid')
    def _compute_can_edit_content(self):
        """會議記錄內容：擁有者、管理者，加上建立者、行事曆主辦人與參與者（使用者 12/18 決定）。
        寫入權由 security.xml 的 note_note_rule_meeting_editors 開放，擁有者專屬欄位在 write 擋下。"""
        user = self.env.user
        for note in self:
            events = note.sudo().calendar_event_ids
            note.can_edit_content = note.can_edit_meeting or (
                note.note_type == 'meeting' and (
                    note.create_uid == user or user in events.user_id
                    or user.partner_id in events.partner_ids))

    # 參與者可以改內容，但這些是擁有者的設定（使用者 12/18）
    OWNER_ONLY_FIELDS = {'user_id', 'meeting_visibility', 'signer_ids', 'note_type', 'state',
                         'calendar_event_ids', 'active', 'company_id'}

    def _check_meeting_owner(self):
        """擁有者功能（錄音等）：參與者有內容的寫入權，要另外擋。"""
        for note in self:
            if not self.env.su and note.note_type == 'meeting' and not note.can_edit_meeting:
                raise AccessError(_('Only the owner of the meeting minutes can do this.'))

    def _check_owner_only_fields(self, vals):
        if self.env.su or not (self.OWNER_ONLY_FIELDS & set(vals)):
            return
        for note in self:
            if note.note_type == 'meeting' and not note.can_edit_meeting:
                raise AccessError(_(
                    'Only the owner of the meeting minutes "%(note)s" (%(owner)s) can change its settings.',
                    note=note.display_name, owner=note.user_id.name or ''))

    def write(self, vals):
        """覆寫 write 方法以實現鎖定檢查

        會議記錄在寄出簽名後，以下欄位將被鎖定：
        - memo (內容)
        - signer_ids (指定簽名者)
        - note_type (類型)
        """
        self._check_owner_only_fields(vals)
        # 定義鎖定欄位清單
        locked_fields = {
            'memo', 'signer_ids', 'note_type',
        }

        # 允許的欄位（即使鎖定也可以修改）
        allowed_fields = {
            'state', 'signature_ids', 'access_token', 'is_locked',
            'all_signed', 'message_ids', 'activity_ids',
            # 筆記相關欄位（會議記錄鎖定時仍可改）
            'stage_id', 'stage_ids', 'tag_ids', 'color', 'sequence',
            'active', 'open', 'date_done',
            # 日曆事件可以在鎖定後新增
            'calendar_event_ids',
            # 錄音/逐字稿（鎖定後仍可操作）
            'recording_ids', 'transcript_ids', 'transcript_html',
            'transcript_state', 'speaker_mapping_ids',
        }

        # 檢查是否嘗試修改鎖定欄位
        fields_to_modify = set(vals.keys())
        locked_fields_to_modify = fields_to_modify & locked_fields

        if locked_fields_to_modify:
            for note in self:
                if note.is_locked:
                    # 重設草稿時允許修改
                    if vals.get('state') == 'draft':
                        continue

                    raise ValidationError(
                        _('Cannot modify locked meeting minutes.\n\n'
                          'The following fields are locked after sending for signature:\n'
                          '- Content (memo)\n'
                          '- Required Signers\n'
                          '- Type\n\n'
                          'To modify, please reset to draft first (this will clear all signatures).')
                    )

        return super().write(vals)

    # ===== Portal 方法 =====
    def _compute_access_url(self):
        """計算 Portal 存取網址"""
        super()._compute_access_url()
        for note in self:
            note.access_url = f'/my/meeting/{note.id}'

    def _get_signer_status(self, partner):
        """檢查特定簽名者的簽名狀態"""
        self.ensure_one()
        signature = self.signature_ids.filtered(
            lambda s: s.partner_id == partner and s.is_signed
        )
        return bool(signature)

    def _has_to_be_signed_by(self, partner):
        """檢查是否需要此人簽名"""
        self.ensure_one()
        return (
            self.note_type == 'meeting'
            and self.state in ('sent', 'partial')
            and partner in self.signer_ids
            and not self._get_signer_status(partner)
        )

    def _has_to_be_signed(self):
        """檢查會議記錄是否需要簽名"""
        self.ensure_one()
        return (
            self.note_type == 'meeting'
            and self.state in ('sent', 'partial')
            and self.signer_ids
            and not self.all_signed
        )

    def _check_all_signed(self):
        """檢查是否全部簽名完成，並更新狀態"""
        for note in self:
            if note.note_type != 'meeting':
                continue

            signed_partners = note.signature_ids.filtered('is_signed').mapped('partner_id')
            if not note.signer_ids:
                continue

            all_signed = all(signer in signed_partners for signer in note.signer_ids)
            some_signed = any(signer in signed_partners for signer in note.signer_ids)

            if all_signed:
                already_signed = note.state == 'signed'
                note.write({'state': 'signed'})
                if not already_signed:
                    note._post_final_signed_pdf()
            elif some_signed and note.state == 'sent':
                note.write({'state': 'partial'})

    def _post_final_signed_pdf(self):
        """全部簽完：產生最終簽名 PDF 並附在 chatter。

        後台 note.signature.action_sign 與 portal 簽名路由都經由
        _check_all_signed 走到這裡（原本只有 portal 路由會產生 PDF）。
        PDF 產生失敗不擋簽名本身，只留訊息與 log。
        """
        self.ensure_one()
        attachments = []
        try:
            with self.env.cr.savepoint():
                pdf = self.env['ir.actions.report'].sudo()._render_qweb_pdf(
                    'dobtor_meeting_minutes.action_report_meeting_minutes',
                    [self.id],
                )[0]
            attachments = [(f'{self.name or self.id} - Signed.pdf', pdf)]
        except Exception:
            _logger.exception('Final signed PDF generation failed for note %s', self.id)
        self.sudo().message_post(
            body=_('All signers have signed. Final signed document attached.')
            if attachments else _('All signers have signed the meeting minutes.'),
            attachments=attachments,
            message_type='notification',
        )

    def _get_signature_for_partner(self, partner):
        """取得特定合作夥伴的簽名記錄"""
        self.ensure_one()
        return self.signature_ids.filtered(lambda s: s.partner_id == partner)[:1]

    # ===== 會議記錄動作 =====
    def action_send_for_signature(self):
        """寄出會議記錄請求簽名"""
        self.ensure_one()
        if self.note_type != 'meeting':
            return

        if not self.calendar_event_ids:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Warning'),
                    'message': _('Please link at least one calendar event before sending for signature.'),
                    'type': 'warning',
                    'sticky': False,
                }
            }

        if not self.signer_ids:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Warning'),
                    'message': _('Please specify at least one signer from the calendar event attendees.'),
                    'type': 'warning',
                    'sticky': False,
                }
            }

        # 驗證簽名者必須是行事曆參與者
        invalid_signers = self.signer_ids - self.available_signer_ids
        if invalid_signers:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Warning'),
                    'message': _('The following signers are not calendar event attendees: %(signers)s',
                                 signers=', '.join(invalid_signers.mapped('name'))),
                    'type': 'warning',
                    'sticky': False,
                }
            }

        # 確保有 access_token
        if not self.access_token:
            self.access_token = str(uuid.uuid4())

        # 為每位簽名者建立簽名記錄（如果不存在）
        existing_signers = self.signature_ids.mapped('partner_id')
        new_signers = self.signer_ids - existing_signers
        if new_signers:
            self.env['note.signature'].create([{
                'note_id': self.id,
                'partner_id': signer.id,
            } for signer in new_signers])

        # 寄出前重新比對：已不是對外的提報（客戶不可見、改內部、改限定聯絡人）自動從客戶版排除
        excluded = self._meeting_items_recheck()
        # 沒指定所屬公司（簽核人分屬多家公司）、所屬公司沒有收件人的客戶可見事項：不會寄給任何人，一併提醒
        unassigned = self._meeting_items_unassigned()
        no_recipient = self._meeting_items_no_recipient()
        # 更新狀態
        self.write({'state': 'sent'})
        # 會議事項凍結成快照：信件、PDF 與之後的簽核都用這一版（之後的變化反映在下次會議的追蹤事項）
        self.meeting_item_ids._take_snapshot()
        warnings = self._meeting_items_send_warnings(excluded, unassigned, no_recipient)
        if warnings:
            self.message_post(body='\n'.join(warnings), message_type='notification')

        # 為每位簽名者發送個別郵件
        template = self.env.ref(
            'dobtor_meeting_minutes.mail_template_meeting_minutes',
            raise_if_not_found=False
        )

        if template:
            failed_signers = []
            for signature in self.signature_ids.filtered(lambda s: not s.is_signed):
                signer_portal_url = signature._get_portal_url()
                try:
                    mail_id = template.with_context(
                        signer_portal_url=signer_portal_url,
                        signer_name=signature.partner_id.name,
                        # 附的 PDF 也只列這位簽核人公司的事項（見 _meeting_items_customer）
                        meeting_items_partner_id=signature.partner_id.id,
                    ).send_mail(
                        self.id,
                        force_send=False,
                        email_values={
                            'recipient_ids': [(4, signature.partner_id.id)],
                            'email_to': signature.partner_id.email,
                        },
                    )
                    # 信件內文附客戶版事項表，只列這位簽核人公司的事項
                    # （不改信件範本：範本是 noupdate、客戶可能改過）
                    items_table = self._meeting_items_table('customer', partner=signature.partner_id)
                    if items_table and mail_id:
                        mail = self.env['mail.mail'].sudo().browse(mail_id)
                        mail.body_html = Markup(mail.body_html or '') + items_table
                except Exception as e:
                    _logger.warning(
                        'Failed to send meeting minutes email to %s: %s',
                        signature.partner_id.name, str(e)
                    )
                    failed_signers.append(signature.partner_id.name)

            if failed_signers:
                self.message_post(
                    body=_('Meeting minutes sent for signature. Failed to notify: %(signers)s',
                           signers=', '.join(failed_signers)),
                    message_type='notification',
                )
            else:
                self.message_post(
                    body=_('Meeting minutes sent for signature to: %(signers)s',
                           signers=', '.join(self.signer_ids.mapped('name'))),
                    message_type='notification',
                )

        message = _('Meeting minutes sent to %(count)d signer(s).', count=len(self.signer_ids))
        if warnings:
            message += '\n' + '\n'.join(warnings)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Success'),
                'message': message,
                'type': 'warning' if warnings else 'success',
                'sticky': bool(warnings),
            }
        }

    def _meeting_items_send_warnings(self, excluded, unassigned, no_recipient):
        names = lambda items: ', '.join(items.mapped(lambda i: i.display_summary or ''))
        warnings = []
        if excluded:
            warnings.append(_('Removed from the customer version (no longer customer-facing): %(items)s',
                              items=names(excluded)))
        if unassigned:
            warnings.append(_('Left out of the customer version until a customer company is set: %(items)s',
                              items=names(unassigned)))
        if no_recipient:
            warnings.append(_('These customer-visible items have no recipient: %(items)s',
                              items=names(no_recipient)))
        return warnings

    def action_view_signatures(self):
        """查看簽名記錄"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Signatures'),
            'res_model': 'note.signature',
            'view_mode': 'list,form',
            'domain': [('note_id', '=', self.id)],
            'context': {'default_note_id': self.id},
        }

    def action_reset_to_draft(self):
        """重設為草稿狀態"""
        self.ensure_one()
        if self.state != 'draft':
            self.write({'state': 'draft'})
            # 清除現有簽名
            self.signature_ids.unlink()
            # 會議事項回到即時
            self.meeting_item_ids._clear_snapshot()
        return True

    def action_preview_portal(self):
        """在 Portal 預覽會議記錄"""
        self.ensure_one()
        if not self.access_token:
            self.access_token = str(uuid.uuid4())
        return {
            'type': 'ir.actions.act_url',
            'url': self.get_portal_url(),
            'target': 'new',
        }

    # ===== 錄音與逐字稿動作 =====
    def action_transcribe_all(self):
        """辨識所有已上傳的錄音"""
        self.ensure_one()
        recordings = self.recording_ids.filtered(lambda r: r.state in ('uploaded', 'error'))
        if not recordings:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Information'),
                    'message': _('No recordings to transcribe.'),
                    'type': 'info',
                    'sticky': False,
                }
            }
        return recordings.action_transcribe()

    # ===== 逐字稿匯出 =====
    def action_export_transcript_txt(self):
        """匯出逐字稿為 TXT 檔"""
        self.ensure_one()
        if not self.transcript_ids:
            raise UserError(_('No transcript available to export.'))

        content = self._format_transcript_for_llm()
        filename = f"transcript_{self.name or self.id}.txt"

        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'type': 'binary',
            'datas': base64.b64encode(content.encode('utf-8')),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'text/plain',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'new',
        }

    def action_export_transcript_srt(self):
        """匯出逐字稿為 SRT 字幕檔"""
        self.ensure_one()
        if not self.transcript_ids:
            raise UserError(_('No transcript available to export.'))

        lines = []
        for idx, seg in enumerate(self.transcript_ids.sorted('time_start'), 1):
            start_srt = self._seconds_to_srt_time(seg.time_start)
            end_srt = self._seconds_to_srt_time(seg.time_end)
            name = seg.speaker_name or seg.speaker_label or ''
            prefix = f'[{name}] ' if name else ''
            lines.append(f'{idx}')
            lines.append(f'{start_srt} --> {end_srt}')
            lines.append(f'{prefix}{seg.text}')
            lines.append('')

        content = '\n'.join(lines)
        filename = f"transcript_{self.name or self.id}.srt"

        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'type': 'binary',
            'datas': base64.b64encode(content.encode('utf-8')),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/x-subrip',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'new',
        }

    @staticmethod
    def _seconds_to_srt_time(seconds):
        """將秒數轉換為 SRT 時間格式 HH:MM:SS,mmm"""
        total_ms = int((seconds or 0) * 1000)
        hours, remainder = divmod(total_ms, 3600000)
        minutes, remainder = divmod(remainder, 60000)
        secs, ms = divmod(remainder, 1000)
        return f'{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}'

    def _transcript_part_numbers(self):
        """{錄音 id: 第幾段}；只有一段時回傳空（不必標示）。"""
        self.ensure_one()
        parts = self.transcript_ids.recording_id.sorted(lambda r: (r.record_start or r.create_date, r.id))
        return {rec.id: no for no, rec in enumerate(parts, 1)} if len(parts) > 1 else {}

    def _format_transcript_for_llm(self, clock=False):
        """將逐字稿格式化為 LLM 輸入文字。

        clock=True：時間改成時鐘時間（錄音開始時刻＋偏移，使用者時區），
        才對得上手記裡的 [HH:MM] 時間標記。
        """
        self.ensure_one()
        base = self._transcript_clock_base() if clock else False
        lines = []
        part_no = self._transcript_part_numbers()
        current_part = None
        for seg in self.transcript_ids.sorted('time_start'):
            if part_no and seg.recording_id != current_part:
                current_part = seg.recording_id
                lines.append(f'=== 第 {part_no.get(seg.recording_id.id, "?")} 段錄音'
                             '（speaker_N 這類編號各段各自編排，不同段的同一編號不一定是同一人）===')
            name = seg.speaker_name or seg.speaker_label or _('Unknown')
            if base:
                at = fields.Datetime.context_timestamp(self, base + timedelta(seconds=seg.time_start or 0))
                time_str = at.strftime('%H:%M:%S')
            else:
                minutes = int(seg.time_start // 60)
                seconds = int(seg.time_start % 60)
                time_str = f'{minutes:02d}:{seconds:02d}'
            lines.append(f'[{time_str}] {name}：{seg.text}')
        return '\n'.join(lines)
