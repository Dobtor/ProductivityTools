# -*- coding: utf-8 -*-

from odoo import _, models
from odoo.exceptions import UserError

from odoo.addons.dobtor_meeting_minutes.models.note_note_summary import SummaryError
from odoo.addons.dobtor_twm_speech.services.asr_client import TwmError

#: TwmError.kind → SummaryError.code
_ERROR_CODES = {
    'auth': 'config_error',
    'timeout': 'timeout',
    'parse': 'parse_error',
}


class NoteNote(models.Model):
    _inherit = 'note.note'

    def _summary_twm_submit(self, instructions, transcript):
        """台灣大摘要 API — 同步：指示放 prompt、逐字稿放 text，一次取回全文。"""
        self.ensure_one()
        company = self._get_summary_company()
        try:
            account = company._get_twm_account()
        except UserError as e:
            raise SummaryError('config_error', str(e)) from e
        if not company.twm_summary_model or not company.twm_summary_model_provider:
            raise SummaryError('config_error', _(
                'Please set the Taiwan Mobile summary model and its provider in Settings > Productivity Tools.'
            ))
        try:
            text = account._asr_client().summarize(
                company.twm_summary_model,
                company.twm_summary_model_provider,
                transcript,
                prompt=self._summary_instructions_only(instructions),
            )
        except TwmError as e:
            if e.http_status == 404:
                # ★ V3.4 開發應用版沒有摘要 API，POC 主機也沒有：這是開通問題，重試沒用
                raise SummaryError('config_error', _(
                    'This Taiwan Mobile account has no summary API. '
                    'Ask Taiwan Mobile to enable it, or choose another summary provider.'
                ), response_snippet=e.snippet) from e
            raise SummaryError(
                _ERROR_CODES.get(e.kind, 'provider_error'),
                f'Taiwan Mobile summary: {e.message}',
                response_snippet=e.snippet,
            ) from e
        return 'done', text
