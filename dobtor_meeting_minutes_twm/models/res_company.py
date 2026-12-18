# -*- coding: utf-8 -*-

from odoo import _, fields, models
from odoo.exceptions import UserError

from odoo.addons.dobtor_twm_speech.services.asr_client import TwmError


class ResCompany(models.Model):
    _inherit = 'res.company'

    transcription_provider = fields.Selection(
        selection_add=[('twm', 'Taiwan Mobile ASR')],
        ondelete={'twm': 'set default'},
    )
    summary_provider = fields.Selection(
        selection_add=[('twm', 'Taiwan Mobile Summary')],
        ondelete={'twm': 'set null'},
    )
    twm_account_id = fields.Many2one(
        'twm.speech.account',
        string='Taiwan Mobile Account',
        domain="[('service', '=', 'asr'), '|', ('company_id', '=', False), ('company_id', '=', id)]",
        help='Account used for both speech recognition and summary.',
    )
    twm_asr_model_name = fields.Char(
        string='Taiwan Mobile ASR Model',
        help='Model code (not display name) used for file recognition, e.g. bronci-e-model-taigi-20260301. '
             'Required: the account default may be a real-time-only model. '
             'Use "List Models" on the Taiwan Mobile account.',
    )
    twm_convert_audio = fields.Boolean(
        string='Convert Audio to WAV',
        default=False,
        help='Convert browser recordings (webm/ogg) to 16 kHz mono WAV with ffmpeg before uploading. '
             'Not needed: Taiwan Mobile accepts webm directly (tested 2026-11).',
    )
    twm_summary_model = fields.Char(
        string='Taiwan Mobile Summary Model',
        help='Model name from Taiwan Mobile "summary models" list (use "List Models" on the account).',
    )
    twm_summary_model_provider = fields.Char(
        string='Taiwan Mobile Summary Model Provider',
        help='Provider of the summary model, e.g. twm / openai / azure / private. '
             'Use "twm" or "private" to keep data inside Taiwan Mobile.',
    )

    def _get_twm_account(self):
        self.ensure_one()
        # sudo：帳號只有系統管理員讀得到，但轉錄是以同仁自己的身分執行
        account = self.sudo().twm_account_id
        if not account or not account.active:
            raise UserError(_('Please choose a Taiwan Mobile account in Settings > To-Do.'))
        return account

    def _transcription_test_twm(self):
        """設定頁「Run Test」：台灣大的服務狀態＋登入。"""
        account = self._get_twm_account()
        try:
            account._asr_client().health()
            account._get_token(force=True)
        except TwmError as e:
            raise UserError(_('Taiwan Mobile connection failed: %s', e.message)) from e


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    twm_account_id = fields.Many2one(related='company_id.twm_account_id', readonly=False)
    twm_asr_model_name = fields.Char(related='company_id.twm_asr_model_name', readonly=False)
    twm_convert_audio = fields.Boolean(related='company_id.twm_convert_audio', readonly=False)
    twm_summary_model = fields.Char(related='company_id.twm_summary_model', readonly=False)
    twm_summary_model_provider = fields.Char(
        related='company_id.twm_summary_model_provider', readonly=False,
    )
