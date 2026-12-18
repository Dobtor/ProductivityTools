# -*- coding: utf-8 -*-

import logging
import shutil
import subprocess
import time

from odoo import _, models
from odoo.exceptions import UserError

from odoo.addons.dobtor_meeting_minutes.models.note_recording import TranscribeError
from odoo.addons.dobtor_twm_speech.services.asr_client import (
    TASK_CANCELED, TASK_FAILED, TASK_STATUS_LABELS, TASK_SUCCEEDED, TwmError,
)

_logger = logging.getLogger(__name__)

#: 輪詢間隔與上限（秒）。★ 上限要低於核心的 STALE_PROCESSING_MINUTES（30 分），
#: 否則還在等台灣大時就會被清理 cron 判成死掉的 worker。
POLL_INTERVAL = 5
MAX_POLL_WAIT = 25 * 60
#: ★ 實測：任務剛變成「成功」時，逐字稿檔偶爾還沒產生好，editor-resource 回
#: code 500（SRT file not found）；隔幾秒再取就有。
SEGMENT_RETRIES = 5
SEGMENT_RETRY_INTERVAL = 3
FFMPEG_TIMEOUT = 300
#: 台灣大文件範例用 mp3；這兩種不轉
PASSTHROUGH_FORMATS = ('wav', 'mp3')

#: TwmError.kind → TranscribeError.code
_ERROR_CODES = {
    'auth': 'config_error',
    'network': 'network_error',
    'timeout': 'timeout',
    'http': 'http_error',
    'remote': 'http_error',
    'parse': 'parse_error',
}


class NoteRecording(models.Model):
    _inherit = 'note.recording'

    def _get_transcription_model_code(self, provider):
        if provider == 'twm':
            return self._get_transcription_company().twm_asr_model_name
        return super()._get_transcription_model_code(provider)

    def _transcribe_twm(self):
        """台灣大 ASR — 上傳音檔建立任務 → 輪詢 → 取回含時間的段落。"""
        self.ensure_one()
        company = self._get_transcription_company()
        try:
            account = company._get_twm_account()
        except UserError as e:
            raise TranscribeError('config_error', str(e)) from e
        if not company.twm_asr_model_name:
            # ★ 不指定模型時台灣大用預設模型，而 POC 的預設模型（myvoca）是
            #   即時辨識專用，檔案辨識一律失敗（EAS1105）—— 所以這裡要求明確指定。
            raise TranscribeError('config_error', _(
                'Please set the Taiwan Mobile ASR model for file recognition in Settings '
                '(use "List Models" on the Taiwan Mobile account; real-time-only models cannot be used).'
            ))
        client = account._asr_client()

        audio, filename, mimetype = self._twm_prepare_audio(company)
        _logger.info('TWM ASR: uploading recording %s (%d bytes, %s)', self.id, len(audio), filename)
        try:
            task_id = client.create_task(
                audio, filename, mimetype,
                title=self.name or filename,
                description=self.note_id.name or '',
                model_name=company.twm_asr_model_name,
            )
        except TwmError as e:
            raise self._twm_transcribe_error(e, uploading=True) from e

        waited = 0
        while True:
            try:
                task = client.get_task(task_id)
            except TwmError as e:
                raise self._twm_transcribe_error(e) from e
            status = task.get('status')
            if status == TASK_SUCCEEDED:
                break
            if status in (TASK_FAILED, TASK_CANCELED):
                raise TranscribeError('http_error', _(
                    'Taiwan Mobile ASR task %(task)s %(state)s: %(reason)s',
                    task=task_id, state=TASK_STATUS_LABELS.get(status, status),
                    reason=task.get('resultComment') or task.get('errorCode') or '-',
                ))
            if waited >= MAX_POLL_WAIT:
                raise TranscribeError('timeout', _(
                    'Taiwan Mobile ASR task %(task)s not finished after %(sec)d seconds (status %(state)s).',
                    task=task_id, sec=MAX_POLL_WAIT, state=TASK_STATUS_LABELS.get(status, status),
                ))
            time.sleep(POLL_INTERVAL)
            waited += POLL_INTERVAL

        for attempt in range(1, SEGMENT_RETRIES + 1):
            try:
                segments = client.get_segments(task_id)
                break
            except TwmError as e:
                if e.kind != 'remote' or attempt == SEGMENT_RETRIES:
                    raise self._twm_transcribe_error(e) from e
                time.sleep(SEGMENT_RETRY_INTERVAL)

        if account.delete_remote_task:
            try:
                client.delete_task(task_id)
            except TwmError as e:
                _logger.warning('TWM ASR: could not delete remote task %s: %s', task_id, e.message)

        _logger.info('TWM ASR: recording %s done, %d segments', self.id, len(segments))
        # 台灣大每段帶 speaker（speaker_1、speaker_2…）；沒有時歸同一位
        return [{
            'speaker': seg.get('speaker') or 'SPEAKER_00',
            'start': seg['start'],
            'end': seg['end'],
            'text': seg['text'],
            'confidence': 0,
        } for seg in segments]

    def _twm_prepare_audio(self, company):
        """回傳 (bytes, filename, mimetype)；webm/ogg 等視設定轉成 16kHz 單聲道 wav。"""
        audio = self._read_audio_bytes()
        fmt = (self.file_format or 'webm').lower()
        if fmt in PASSTHROUGH_FORMATS or not company.twm_convert_audio:
            return audio, f'recording_{self.id}.{fmt}', f'audio/{fmt}'
        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:
            _logger.warning('TWM ASR: ffmpeg not found, uploading %s as-is', fmt)
            return audio, f'recording_{self.id}.{fmt}', f'audio/{fmt}'
        try:
            proc = subprocess.run(
                [ffmpeg, '-hide_banner', '-loglevel', 'error', '-i', 'pipe:0',
                 '-ac', '1', '-ar', '16000', '-f', 'wav', 'pipe:1'],
                input=audio, capture_output=True, timeout=FFMPEG_TIMEOUT, check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise TranscribeError('internal_error', _('Audio conversion timed out.')) from e
        if proc.returncode != 0 or not proc.stdout:
            raise TranscribeError('internal_error', _(
                'Audio conversion failed: %s', (proc.stderr or b'').decode('utf-8', 'replace')[:300],
            ))
        return proc.stdout, f'recording_{self.id}.wav', 'audio/wav'

    @staticmethod
    def _twm_transcribe_error(err, uploading=False):
        code = _ERROR_CODES.get(err.kind, 'http_error')
        if err.http_status == 429:
            code = 'quota_exceeded'
        elif uploading and code in ('http_error', 'network_error', 'timeout'):
            code = 'upload_failed'
        return TranscribeError(
            code, f'Taiwan Mobile ASR: {err.message}',
            http_status=err.http_status, response_snippet=err.snippet, http_url=err.url,
        )
