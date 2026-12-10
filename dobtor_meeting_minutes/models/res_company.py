# -*- coding: utf-8 -*-

import logging

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..utils.constants import API_KEY_PARAMS, TRANSCRIPTION_PROVIDER_SELECTION
from ..utils.security import redact_display_key
from ..utils.crypto import (
    encrypt as crypto_encrypt,
    decrypt as crypto_decrypt,
    is_encrypted,
    get_ciphertext_version,
    bump_key_version,
)

_logger = logging.getLogger(__name__)

API_KEY_PARAM = API_KEY_PARAMS['assemblyai']
OPENAI_KEY_PARAM = API_KEY_PARAMS['api']
# 設定頁欄位 → 對應的 ir.config_parameter（每家服務商一把，加密存放）
_KEY_FIELDS = {
    'transcription_api_key': API_KEY_PARAM,
    'transcription_openai_api_key': OPENAI_KEY_PARAM,
}
# UI 顯示用：當使用者在 UI 看到的字串包含此字元（●）時，視為「未變更」
_MASK_CHAR = '●'


class ResCompany(models.Model):
    """公司擴展 -- 會議記錄設定

    語音辨識與會議摘要都是「可切換服務商」：
    - transcription_provider：核心內建 AssemblyAI / OpenAI Whisper / whisperX，
      其他服務商由外掛模組 selection_add（例：dobtor_meeting_minutes_twm）。
    - summary_provider：核心不內建任何摘要服務商，由外掛模組 selection_add
      （例：dobtor_meeting_minutes_twm、dobtor_ai_bridge_meeting_minutes）。
    """
    _inherit = 'res.company'

    # ===== 語音辨識設定 =====
    transcription_provider = fields.Selection(
        TRANSCRIPTION_PROVIDER_SELECTION,
        string='Transcription Provider', default='assemblyai',
        help='AssemblyAI: cloud API with built-in speaker diarization, no deployment needed.\n'
             'OpenAI Whisper: cloud API, no speaker diarization.\n'
             'Remote whisperX: self-hosted Docker service with GPU.')
    transcription_auto = fields.Boolean(
        string='Transcribe Automatically', default=True,
        help='Transcribe each part of a recording as soon as it is uploaded. '
             'Every recording uses the provider quota, including test recordings.')
    transcription_service_url = fields.Char(
        string='Transcription Service URL',
        help='URL of the whisperX transcription service (e.g. http://gpu-server:8765)',
    )
    # API key 存於 ir.config_parameter（加密），每家服務商一把，見 API_KEY_PARAMS
    transcription_model_size = fields.Selection([
        ('base', 'Base (Fast)'),
        ('medium', 'Medium (Balanced)'),
        ('large-v3', 'Large-v3 (Best Quality)'),
    ], string='Model Size', default='large-v3',
       help='Only used for Remote whisperX mode.')
    transcription_language = fields.Char(
        string='Language',
        default='zh',
        help='Language code for transcription (e.g. zh, en, ja)',
    )

    # ===== 會議摘要設定 =====
    summary_provider = fields.Selection(
        selection=[],
        string='Summary Provider',
        help='Service used to generate meeting summaries from the transcript. '
             'Empty = summary disabled. Options are added by provider modules '
             '(e.g. Taiwan Mobile ASR, AI Hub).',
    )
    summary_prompt_preset = fields.Selection([
        ('formal', 'Formal Meeting Minutes'),
        ('brainstorm', 'Brainstorming Session'),
        ('standup', 'Daily Standup / Sprint Review'),
        ('project', 'Project Status Meeting'),
    ], string='Prompt Preset', default='formal',
       help='Fallback preset — used when no custom template is selected.')
    summary_prompt_template_id = fields.Many2one(
        'note.summary.template',
        string='Custom Summary Template',
        help='Override the preset with a custom template. '
             'Managers can add/edit templates under Meeting Minutes > Summary Templates.',
        domain="[('active', '=', True)]",
    )

    def _transcription_is_ready(self):
        """服務商設定是否足以開始轉錄（自動轉錄前檢查；沒設好就不要每次上傳都報錯）。

        外掛服務商可實作 ``_transcription_ready_<code>()``；沒實作視為已設好。
        """
        self.ensure_one()
        provider = self.transcription_provider
        if not provider:
            return False
        if provider == 'remote':
            return bool(self.transcription_service_url)
        if provider in API_KEY_PARAMS:
            return bool(self.env['ir.config_parameter'].sudo().get_param(API_KEY_PARAMS[provider]))
        handler = getattr(self, f'_transcription_ready_{provider}', None)
        return bool(handler()) if handler else True

    def _transcription_test_connection(self, provider):
        """外掛服務商的連線測試擴充點：實作 `_transcription_test_<code>()` 即可。"""
        self.ensure_one()
        handler = getattr(self, f'_transcription_test_{provider}', None)
        if not handler:
            raise UserError(_('Unknown provider: %s', provider))
        handler()


class ResConfigSettings(models.TransientModel):
    """系統設定擴展 -- 會議記錄設定頁"""
    _inherit = 'res.config.settings'

    def action_test_transcription_connection(self):
        """連線測試 -- 快速驗證 provider 設定是否可用

        不送音檔，只驗證 API key / URL 有效。
        對 AssemblyAI：呼叫 /v2/transcript/LIST?limit=1（驗 key）
        對 OpenAI：呼叫 /v1/models（驗 key）
        對 Remote：呼叫 /health 或根路徑（驗 URL 可連）
        其他（外掛）服務商：呼叫 res.company._transcription_test_<code>()
        """
        self.ensure_one()
        self.execute()  # 保存當前設定
        company = self.env.company
        provider = company.transcription_provider
        if not provider:
            raise UserError(_('Please configure a transcription provider first.'))

        param = API_KEY_PARAMS.get(provider)
        raw_key = self.env['ir.config_parameter'].sudo().get_param(param) if param else ''
        api_key = crypto_decrypt(raw_key, env=self.env) if raw_key else ''

        try:
            if provider == 'assemblyai':
                if not api_key:
                    raise UserError(_('AssemblyAI API key is not configured.'))
                resp = requests.get(
                    'https://api.assemblyai.com/v2/transcript?limit=1',
                    headers={'authorization': api_key},
                    timeout=15,
                )
                self._assert_ok(resp, 'AssemblyAI')
            elif provider == 'api':
                if not api_key:
                    raise UserError(_('OpenAI API key is not configured.'))
                resp = requests.get(
                    'https://api.openai.com/v1/models',
                    headers={'Authorization': f'Bearer {api_key}'},
                    timeout=15,
                )
                self._assert_ok(resp, 'OpenAI')
            elif provider == 'remote':
                url = company.transcription_service_url
                if not url:
                    raise UserError(_('Transcription service URL is not configured.'))
                try:
                    resp = requests.get(f'{url.rstrip("/")}/health', timeout=10)
                except requests.exceptions.RequestException:
                    resp = requests.get(url.rstrip('/'), timeout=10)
                self._assert_ok(resp, 'whisperX')
            else:
                company._transcription_test_connection(provider)
        except requests.exceptions.Timeout:
            raise UserError(_('Connection test timed out.'))
        except requests.exceptions.ConnectionError as e:
            raise UserError(_('Cannot connect: %s', str(e)))

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Connection OK'),
                'message': _('Provider "%s" responded successfully.', provider),
                'type': 'success',
                'sticky': False,
            },
        }

    @api.model
    def _assert_ok(self, resp, provider):
        if resp.ok:
            return
        body = (resp.text or '')[:300]
        raise UserError(_(
            '%(provider)s returned HTTP %(status)s: %(body)s',
            provider=provider, status=resp.status_code, body=body or '(empty body)',
        ))

    # ===== 語音辨識設定 =====
    transcription_provider = fields.Selection(
        related='company_id.transcription_provider',
        readonly=False,
    )
    transcription_auto = fields.Boolean(
        related='company_id.transcription_auto',
        readonly=False,
    )
    transcription_service_url = fields.Char(
        related='company_id.transcription_service_url',
        readonly=False,
    )
    transcription_api_key = fields.Char(
        string='AssemblyAI API Key',
        config_parameter=API_KEY_PARAM,
        help='API key for AssemblyAI. '
             'Once saved, only the last 4 characters are shown. '
             'Leave unchanged (●●●●) to keep the existing key.',
    )
    transcription_api_key_is_set = fields.Boolean(
        compute='_compute_transcription_api_key_is_set',
        help='True when an AssemblyAI API key is already configured.',
    )
    transcription_openai_api_key = fields.Char(
        string='OpenAI API Key',
        config_parameter=OPENAI_KEY_PARAM,
        help='API key for OpenAI Whisper. '
             'Once saved, only the last 4 characters are shown. '
             'Leave unchanged (●●●●) to keep the existing key.',
    )
    transcription_openai_api_key_is_set = fields.Boolean(
        compute='_compute_transcription_api_key_is_set',
        help='True when an OpenAI API key is already configured.',
    )
    transcription_model_size = fields.Selection(
        related='company_id.transcription_model_size',
        readonly=False,
    )
    transcription_language = fields.Char(
        related='company_id.transcription_language',
        readonly=False,
    )

    # ===== 會議摘要設定 =====
    summary_provider = fields.Selection(
        related='company_id.summary_provider',
        readonly=False,
    )
    summary_prompt_preset = fields.Selection(
        related='company_id.summary_prompt_preset',
        readonly=False,
    )
    summary_prompt_template_id = fields.Many2one(
        related='company_id.summary_prompt_template_id',
        readonly=False,
    )

    @api.depends('transcription_api_key', 'transcription_openai_api_key')
    def _compute_transcription_api_key_is_set(self):
        """Computed for UI hints — indicates whether each key is already set."""
        ICP = self.env['ir.config_parameter'].sudo()
        assemblyai_set = bool(ICP.get_param(API_KEY_PARAM, ''))
        openai_set = bool(ICP.get_param(OPENAI_KEY_PARAM, ''))
        for rec in self:
            rec.transcription_api_key_is_set = assemblyai_set
            rec.transcription_openai_api_key_is_set = openai_set

    @api.model
    def get_values(self):
        """讀設定時解密 + 遮蔽顯示"""
        res = super().get_values()
        for field_name in _KEY_FIELDS:
            stored = res.get(field_name) or ''
            if not stored:
                continue
            try:
                real_key = crypto_decrypt(stored, env=self.env)
            except Exception:
                _logger.exception('[security] Failed to decrypt %s — showing redacted placeholder', field_name)
                real_key = stored
            res[field_name] = redact_display_key(real_key, visible_tail=4)
        return res

    def set_values(self):
        """寫設定時（每把金鑰各自判斷）：
        - 若顯示仍是遮蔽值（含 ●）或空值但舊值存在 → 不覆寫（保留既有加密值）
        - 若真實值變更 → 加密後寫入 + 審計
        """
        ICP = self.env['ir.config_parameter'].sudo()
        for field_name, param in _KEY_FIELDS.items():
            stored = ICP.get_param(param, '')
            new_value = self[field_name] or ''
            if bool(stored) and (_MASK_CHAR in new_value or not new_value):
                # 恢復已加密的原值，讓 super().set_values() 寫回同一筆加密值
                self[field_name] = stored
                continue
            # 以解密後的純文字作為比對基準
            current_plain = crypto_decrypt(stored, env=self.env) if stored else ''
            if new_value and new_value != current_plain:
                # 真實變更 — 先記錄稽核，然後加密寫入
                self._audit_api_key_change(
                    current_plain, new_value, label=self._fields[field_name].string,
                )
                self[field_name] = crypto_encrypt(new_value, env=self.env)
        super().set_values()

    def action_rotate_transcription_api_key(self):
        """觸發 key rotation：提升 version 號 + re-encrypt 舊資料

        前置：管理員已將：
        - 舊 key 移到 DOBTOR_MM_FERNET_KEY_OLD_1
        - 新 key 放 DOBTOR_MM_FERNET_KEY
        然後點此按鈕。
        """
        self.ensure_one()
        self._reencrypt_api_keys()
        bump_key_version(self.env)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Key Rotation Completed'),
                'message': _('All stored API keys have been re-encrypted with the new key.'),
                'type': 'success',
                'sticky': False,
            },
        }

    @api.model
    def _reencrypt_api_keys(self):
        """Re-encrypt all ir.config_parameter API keys that are older than current version"""
        ICP = self.env['ir.config_parameter'].sudo()
        current_version = int(ICP.get_param('dobtor_meeting_minutes.fernet_key_version', '1'))
        for param in _KEY_FIELDS.values():
            raw = ICP.get_param(param, '')
            if not raw or not is_encrypted(raw):
                continue
            stored_version = get_ciphertext_version(raw)
            if stored_version == current_version:
                continue
            plaintext = crypto_decrypt(raw, env=self.env)
            if plaintext:
                ICP.set_param(param, crypto_encrypt(plaintext, env=self.env))
                _logger.warning(
                    '[security] Re-encrypted %s from v%s to v%s',
                    param, stored_version, current_version,
                )

    @api.model
    def _cron_reencrypt_api_keys(self):
        """Cron: 確保所有加密值使用最新 key version"""
        self._reencrypt_api_keys()

    def _audit_api_key_change(self, old_key, new_key, label='Transcription API key'):
        """記錄 API key 變更供稽核

        寫入：
        - server log（一律寫）
        - ir.logging（供後台檢索）
        - 當 res.company 支援 mail.thread 時 message_post
        """
        user = self.env.user
        old_disp = redact_display_key(old_key) if old_key else '(empty)'
        new_disp = redact_display_key(new_key) if new_key else '(empty)'
        msg = (
            f'{label} changed by {user.login} '
            f'({user.name}, id={user.id}) '
            f'from {old_disp} to {new_disp}'
        )
        _logger.warning('[security] %s', msg)

        try:
            self.env['ir.logging'].sudo().create({
                'name': 'dobtor_meeting_minutes.security',
                'type': 'server',
                'dbname': self.env.cr.dbname,
                'level': 'WARNING',
                'message': msg,
                'path': __name__,
                'func': 'set_values',
                'line': '0',
            })
        except Exception:
            _logger.exception('ir.logging audit failed')

        try:
            if hasattr(self.env.company, 'message_post'):
                self.env.company.message_post(
                    body=msg,
                    subject=_('Transcription API key updated'),
                    message_type='notification',
                )
        except Exception:
            _logger.exception('message_post audit failed')
