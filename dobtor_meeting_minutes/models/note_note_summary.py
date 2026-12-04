# -*- coding: utf-8 -*-
"""會議摘要（自 dobtor_ai_chatbot_meeting_minutes 收回核心，改為可切換服務商）"""

import logging
import os
import re
import threading
import time
import traceback as tb_module

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import plaintext2html

from ..utils.constants import (
    STALE_PROCESSING_MINUTES,
    SUMMARY_STATE_SELECTION,
    SUMMARY_PENDING_TIMEOUT_MINUTES,
    VALID_SUMMARY_ERROR_CODES,
)
from ..utils.security import mask_secrets

_logger = logging.getLogger(__name__)

SUMMARY_PROMPT_PRESETS = {
    'formal': {
        'name': 'Formal Meeting Minutes',
        'name_zh': '正式會議記錄',
        'prompt': (
            '你是專業的會議記錄助理。請根據以下逐字稿產生結構化的會議摘要。\n\n'
            '## 輸出格式（使用 HTML 標籤）\n'
            '1. <h4>會議主題</h4>：一句話概述\n'
            '2. <h4>出席者</h4>：列出所有發言者\n'
            '3. <h4>討論要點</h4>：分點列出主要討論內容\n'
            '4. <h4>決議事項</h4>：明確的決定，含負責人\n'
            '5. <h4>待辦事項</h4>：具體的 action items，含負責人與期限\n\n'
            '請使用繁體中文回覆，輸出為 HTML 格式。\n\n'
            '## 逐字稿\n{transcript}'
        ),
    },
    'brainstorm': {
        'name': 'Brainstorming Session',
        'name_zh': '腦力激盪紀要',
        'prompt': (
            '你是創意會議的記錄助理。請根據以下逐字稿整理出腦力激盪的結果。\n\n'
            '## 輸出格式（使用 HTML 標籤）\n'
            '1. <h4>主題</h4>：討論的核心問題\n'
            '2. <h4>提出的想法</h4>：列出所有被提及的想法或方案，標注提出者\n'
            '3. <h4>篩選結果</h4>：哪些想法被認可、哪些被排除，附原因\n'
            '4. <h4>下一步行動</h4>：後續要做的事\n\n'
            '請使用繁體中文回覆，輸出為 HTML 格式。\n\n'
            '## 逐字稿\n{transcript}'
        ),
    },
    'standup': {
        'name': 'Daily Standup / Sprint Review',
        'name_zh': '每日站會 / Sprint 回顧',
        'prompt': (
            '你是敏捷開發團隊的會議記錄助理。請根據以下逐字稿整理站會或回顧會議。\n\n'
            '## 輸出格式（使用 HTML 標籤）\n'
            '依每位發言者分段：\n'
            '<h4>[姓名]</h4>\n'
            '<ul>\n'
            '  <li><b>昨天完成</b>：...</li>\n'
            '  <li><b>今天計畫</b>：...</li>\n'
            '  <li><b>遇到的阻礙</b>：...</li>\n'
            '</ul>\n\n'
            '最後加上 <h4>需要協調的事項</h4>。\n\n'
            '請使用繁體中文回覆，輸出為 HTML 格式。\n\n'
            '## 逐字稿\n{transcript}'
        ),
    },
    'project': {
        'name': 'Project Status Meeting',
        'name_zh': '專案進度會議',
        'prompt': (
            '你是專案管理的會議記錄助理。請根據以下逐字稿產生專案進度會議摘要。\n\n'
            '## 輸出格式（使用 HTML 標籤）\n'
            '1. <h4>專案概況</h4>：目前整體狀態（正常/延遲/風險）\n'
            '2. <h4>各模組進度</h4>：依負責人或模組分段報告\n'
            '3. <h4>風險與問題</h4>：需要注意的風險和待解問題\n'
            '4. <h4>決議事項</h4>：會議中做出的決定\n'
            '5. <h4>下次里程碑</h4>：下一個檢查點的日期和目標\n\n'
            '請使用繁體中文回覆，輸出為 HTML 格式。\n\n'
            '## 逐字稿\n{transcript}'
        ),
    },
}


class SummaryError(Exception):
    """分類化的摘要錯誤 — 服務商實作一律丟這個，核心負責寫紀錄與狀態。"""

    def __init__(self, code, message, response_snippet=None):
        self.code = code if code in VALID_SUMMARY_ERROR_CODES else 'internal_error'
        self.message = message
        self.response_snippet = response_snippet
        super().__init__(message)


class NoteNote(models.Model):
    """會議摘要 — 可切換服務商

    服務商介面（外掛模組在 note.note 上實作，並對 res.company.summary_provider
    做 selection_add）：

    * ``_summary_<code>_submit(self, instructions, transcript)``
        回傳 ``('done', html)``：同步完成；或 ``('pending', external_ref)``：
        已送出、要等之後查詢。失敗一律丟 ``SummaryError``。
    * ``_summary_<code>_poll(self, external_ref)``（只有非同步服務商需要）
        回傳 ``('done', html)`` 或 ``('pending', None)``；失敗丟 ``SummaryError``。

    ``instructions`` 是摘要範本（可能含 ``{transcript}`` 佔位），``transcript`` 是
    逐字稿文字；兩者分開給，讓「指示」與「內容」分欄送的服務商（例：台灣大）
    不必自己拆。需要單一字串的服務商用 ``_compose_summary_prompt()``。

    ★ 服務商在送出當下記在 note.summary.log.provider；輪詢只看那個欄位，
      公司中途切換服務商不影響已送出的工作。
    """
    _inherit = 'note.note'

    meeting_summary = fields.Html(
        string='Meeting Summary',
    )
    summary_state = fields.Selection(
        selection=SUMMARY_STATE_SELECTION,
        string='Summary Status', default='none',
    )
    summary_worker_pid = fields.Integer(
        string='Summary Worker PID',
        help='PID of the thread currently generating summary — cleared on completion.',
    )
    summary_worker_started_at = fields.Datetime()
    summary_log_ids = fields.One2many(
        'note.summary.log', 'note_id',
        string='Summary History',
    )

    # ------------------------------------------------------------------
    # 觸發
    # ------------------------------------------------------------------
    def _get_summary_company(self):
        self.ensure_one()
        return self.company_id or self.env.company

    def action_generate_summary(self):
        """從逐字稿產生會議摘要（背景執行）"""
        self.ensure_one()
        if not self.transcript_ids:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Warning'),
                    'message': _('No transcript available. Please transcribe recordings first.'),
                    'type': 'warning',
                    'sticky': False,
                }
            }
        if self.summary_state == 'processing':
            raise UserError(_('A summary is already being generated for this meeting.'))

        provider = self._get_summary_company().summary_provider
        if not provider:
            raise UserError(_(
                'Please choose a Summary Provider in Settings > To-Do.'
            ))

        self.write({'summary_state': 'processing'})

        # 交易 commit 後才啟動 thread（同 action_transcribe 的作法）：
        # thread 一定看得到 processing 狀態；交易若 rollback，thread 不會啟動。
        db_name = self.env.cr.dbname
        note_id = self.id
        uid = self.env.uid
        worker = self._async_summary_worker

        def _start_worker():
            threading.Thread(
                target=worker,
                args=(db_name, uid, note_id, provider),
                daemon=True,
            ).start()

        self.env.cr.postcommit.add(_start_worker)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Summary Generation Started'),
                'message': _('Generating summary in background. You will be notified when complete.'),
                'type': 'info',
                'sticky': False,
            }
        }

    @api.model
    def _async_summary_worker(self, db_name, uid, note_id, provider):
        """獨立 thread：執行一次摘要並通知"""
        import odoo
        registry = odoo.registry(db_name)

        with registry.cursor() as cr:
            env = api.Environment(cr, uid, {})
            note = env['note.note'].browse(note_id)
            try:
                note.write({
                    'summary_worker_pid': os.getpid(),
                    'summary_worker_started_at': fields.Datetime.now(),
                })
                cr.commit()
            except Exception:
                cr.rollback()

            try:
                note._run_summary(provider)
                cr.commit()
            except Exception:
                # _run_summary 已自行把錯誤寫成紀錄；走到這裡代表連寫紀錄都失敗
                cr.rollback()
                env.invalidate_all()
                _logger.exception('[summary] note=%s worker crashed', note_id)
                note.write({'summary_state': 'error'})
                cr.commit()

            try:
                note.write({'summary_worker_pid': 0, 'summary_worker_started_at': False})
                note._notify_summary_update()
                cr.commit()
            except Exception:
                cr.rollback()
                _logger.exception('[summary] note=%s final bookkeeping failed', note_id)

    # ------------------------------------------------------------------
    # 執行與分派
    # ------------------------------------------------------------------
    def _run_summary(self, provider):
        """送出一次摘要：同步服務商直接寫結果，非同步服務商轉成 pending 紀錄。

        不 commit（由呼叫端決定），錯誤一律寫成紀錄而不往外丟。回傳該次紀錄。
        """
        self.ensure_one()
        company = self._get_summary_company()
        template = company.summary_prompt_template_id
        started_at = fields.Datetime.now()
        t0 = time.monotonic()
        log_vals = {
            'note_id': self.id,
            'provider': provider,
            'template_id': template.id if template else False,
            'attempt_no': self.env['note.summary.log'].sudo().search_count([('note_id', '=', self.id)]) + 1,
            'started_at': started_at,
        }
        try:
            # 名詞對照放最前面：讓 AI 依此修正逐字稿裡的專有名詞錯字
            instructions = self._summary_glossary_context() + (self._get_default_summary_prompt() or '')
            transcript = self._format_transcript_for_llm()
            log_vals.update({
                'prompt_length': len(instructions or ''),
                'transcript_length': len(transcript or ''),
            })
            if not transcript:
                raise SummaryError('config_error', _('No transcript available.'))
            status, payload = self._summary_dispatch_submit(provider, instructions, transcript)
        except SummaryError as e:
            return self._summary_fail(log_vals, e.code, e.message, t0, snippet=e.response_snippet)
        except Exception as e:  # noqa: BLE001 — 任何未預期錯誤都要留紀錄
            _logger.exception('[summary] note=%s provider=%s unexpected error', self.id, provider)
            return self._summary_fail(log_vals, 'internal_error', str(e), t0)

        if status == 'pending':
            log = self.env['note.summary.log'].sudo().create({
                **log_vals,
                'state': 'pending',
                'external_ref': payload,
                'request_latency_ms': int((time.monotonic() - t0) * 1000),
            })
            return log
        return self._summary_succeed(log_vals, payload, t0)

    def _summary_dispatch_submit(self, provider, instructions, transcript):
        handler = getattr(self, f'_summary_{provider}_submit', None)
        if not handler:
            raise SummaryError(
                'config_error',
                _('Summary provider "%s" is not available. Is its module installed?', provider),
            )
        result = handler(instructions, transcript)
        if not (isinstance(result, tuple) and len(result) == 2 and result[0] in ('done', 'pending')):
            raise SummaryError('parse_error', _('Summary provider returned an invalid result.'))
        if result[0] == 'pending' and not result[1]:
            raise SummaryError('parse_error', _('Asynchronous provider returned no reference.'))
        return result

    def _summary_succeed(self, log_vals, content, t0, log=None):
        html = self._summary_normalize_html(content)
        if not html:
            return self._summary_fail(log_vals, 'empty_response', _('AI returned empty summary.'), t0, log=log)
        vals = {
            'state': 'success',
            'response_length': len(html),
            'ended_at': fields.Datetime.now(),
        }
        if t0:
            vals['request_latency_ms'] = int((time.monotonic() - t0) * 1000)
        if log:
            log.write(vals)
        else:
            log = self.env['note.summary.log'].sudo().create({**log_vals, **vals})
        self.write({'meeting_summary': html, 'summary_state': 'done'})
        return log

    def _summary_fail(self, log_vals, code, message, t0, snippet=None, log=None):
        _logger.warning('[summary] note=%s code=%s: %s', self.id, code, message)
        vals = {
            'state': code,
            'error_message': (message or '') + (f'\n\n{snippet}' if snippet else ''),
            'traceback': mask_secrets(tb_module.format_exc()) if code == 'internal_error' else False,
            'ended_at': fields.Datetime.now(),
        }
        if t0:
            vals['request_latency_ms'] = int((time.monotonic() - t0) * 1000)
        if log:
            log.write(vals)
        else:
            log = self.env['note.summary.log'].sudo().create({**log_vals, **vals})
        self.write({'summary_state': 'error'})
        return log

    @api.model
    def _summary_normalize_html(self, content):
        """服務商回傳純文字時轉成 HTML；已是 HTML 就原樣保留。"""
        content = (content or '').strip()
        if not content:
            return ''
        if re.search(r'<(p|h[1-6]|ul|ol|li|div|br|table|b|strong)\b', content, re.I):
            return content
        return plaintext2html(content)

    # ------------------------------------------------------------------
    # 給服務商用的小工具
    # ------------------------------------------------------------------
    @api.model
    def _compose_summary_prompt(self, instructions, transcript):
        """需要「指示＋逐字稿」單一字串的服務商用。"""
        if '{transcript}' in (instructions or ''):
            return instructions.replace('{transcript}', transcript)
        return f'{instructions}\n\n{transcript}'

    @api.model
    def _summary_instructions_only(self, instructions):
        """逐字稿另外送（附件或獨立欄位）的服務商用：拿掉 {transcript} 佔位。"""
        return (instructions or '').replace('{transcript}', '').strip()

    # ------------------------------------------------------------------
    # 非同步服務商的輪詢
    # ------------------------------------------------------------------
    @api.model
    def _cron_poll_pending_summaries(self, limit=50):
        """查詢已送出、還在等結果的摘要（非同步服務商）"""
        Log = self.env['note.summary.log'].sudo()
        deadline = fields.Datetime.subtract(
            fields.Datetime.now(), minutes=SUMMARY_PENDING_TIMEOUT_MINUTES,
        )
        for log in Log.search([('state', '=', 'pending')], limit=limit, order='id'):
            note = log.note_id
            try:
                with self.env.cr.savepoint():
                    note._summary_poll_one(log, deadline)
            except Exception:
                _logger.exception('[summary] polling log=%s failed', log.id)
                continue
            if log.state != 'pending':
                note._notify_summary_update()
        return True

    def _summary_poll_one(self, log, deadline):
        self.ensure_one()
        if log.started_at and log.started_at < deadline:
            self._summary_fail({}, 'timeout', _(
                'No result from the provider after %d minutes.', SUMMARY_PENDING_TIMEOUT_MINUTES,
            ), None, log=log)
            return
        handler = getattr(self, f'_summary_{log.provider}_poll', None)
        if not handler:
            self._summary_fail({}, 'config_error', _(
                'Summary provider "%s" is not available any more. Is its module installed?',
                log.provider,
            ), None, log=log)
            return
        try:
            status, payload = handler(log.external_ref)
        except SummaryError as e:
            self._summary_fail({}, e.code, e.message, None, snippet=e.response_snippet, log=log)
            return
        if status == 'done':
            self._summary_succeed({}, payload, None, log=log)

    # ------------------------------------------------------------------
    # 清理與通知
    # ------------------------------------------------------------------
    @api.model
    def _cleanup_stale_summaries(self):
        """摘要 worker 掛掉時把狀態收回來（由錄音的 stale cron 呼叫）

        ★ 正在等非同步服務商（有 pending 紀錄）的不算 stale：那段等待由
          `_cron_poll_pending_summaries` 負責逾時。
        """
        now = fields.Datetime.now()
        timeout = fields.Datetime.subtract(now, minutes=STALE_PROCESSING_MINUTES)
        processing = self.search([('summary_state', '=', 'processing')])
        if not processing:
            return
        pending_note_ids = set(self.env['note.summary.log'].search([
            ('note_id', 'in', processing.ids), ('state', '=', 'pending'),
        ]).mapped('note_id').ids)
        Recording = self.env['note.recording']
        stale = processing.filtered(lambda n: n.id not in pending_note_ids and (
            (n.write_date and n.write_date < timeout)
            or (n.summary_worker_pid and n.summary_worker_started_at
                and n.summary_worker_started_at < fields.Datetime.subtract(now, seconds=60)
                and not Recording._is_pid_alive(n.summary_worker_pid))
        ))
        if not stale:
            return
        _logger.info('Cleaning up %d stale processing summaries', len(stale))
        Log = self.env['note.summary.log']
        Log.create([{
            'note_id': note.id,
            'provider': note._get_summary_company().summary_provider or False,
            'attempt_no': Log.search_count([('note_id', '=', note.id)]) + 1,
            'state': 'stale_worker',
            'error_message': _('Summary worker stopped without finishing.'),
            'started_at': note.summary_worker_started_at or note.write_date,
            'ended_at': now,
        } for note in stale])
        stale.write({
            'summary_state': 'error',
            'summary_worker_pid': 0,
            'summary_worker_started_at': False,
        })

    def _notify_summary_update(self):
        self.ensure_one()
        try:
            target_partner = self.user_id.partner_id or self.env.user.partner_id
            self.env['bus.bus']._sendone(
                target_partner,
                'note_recording/summary_update',
                {'note_id': self.id, 'summary_state': self.summary_state},
            )
        except Exception:
            _logger.exception('Failed to send bus notification for summary %s', self.id)

    # ------------------------------------------------------------------
    # 其他動作
    # ------------------------------------------------------------------
    def action_apply_summary_to_memo(self):
        """將摘要寫入 memo 欄位"""
        self.ensure_one()
        if self.is_locked:
            raise UserError(_('Meeting minutes is locked. Cannot modify content.'))
        if not self.meeting_summary:
            raise UserError(_('No summary available to apply.'))
        self.memo = (self.memo or '') + '<hr/>' + self.meeting_summary
        return True

    def _get_default_summary_prompt(self):
        """取得摘要指示 — 優先順序：
        1. company.summary_prompt_template_id（管理員自定的範本）
        2. 依 preset code 在 note.summary.template 查詢（seed 資料）
        3. 降級到硬編 SUMMARY_PROMPT_PRESETS
        """
        company = (self._get_summary_company() if self else False) or self.env.company

        tmpl = company.summary_prompt_template_id
        if tmpl and tmpl.active and tmpl.prompt:
            return tmpl.prompt

        preset_key = company.summary_prompt_preset or 'formal'
        tmpl = self.env['note.summary.template'].search(
            [('code', '=', preset_key), ('active', '=', True)], limit=1,
        )
        if tmpl and tmpl.prompt:
            return tmpl.prompt

        if preset_key in SUMMARY_PROMPT_PRESETS:
            return SUMMARY_PROMPT_PRESETS[preset_key]['prompt']
        return SUMMARY_PROMPT_PRESETS['formal']['prompt']

    @api.model
    def get_summary_prompt_presets(self):
        """回傳可用的 prompt 範本清單（優先從資料表讀，fallback 到常數）"""
        templates = self.env['note.summary.template'].search([('active', '=', True)])
        if templates:
            return [
                {'key': t.code, 'name': t.name, 'name_zh': t.name, 'description': t.description or ''}
                for t in templates
            ]
        return [
            {'key': k, 'name': v['name'], 'name_zh': v['name_zh']}
            for k, v in SUMMARY_PROMPT_PRESETS.items()
        ]
