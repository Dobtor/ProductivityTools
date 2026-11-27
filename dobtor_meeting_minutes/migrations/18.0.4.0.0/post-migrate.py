# -*- coding: utf-8 -*-
"""18.0.4.0.0 — API key 改成每家服務商一把。

升級前只有一把 `dobtor_meeting_minutes.transcription_api_key`，給 AssemblyAI 或
OpenAI 共用。升級後那把歸 AssemblyAI，OpenAI 另用 `...openai_api_key`。

★ 有公司選 OpenAI Whisper 時，舊那把其實是 OpenAI 的 key → 複製一份到 OpenAI；
  若沒有任何公司選 AssemblyAI，就把它從 AssemblyAI 那格移走，免得之後切到
  AssemblyAI 時拿 OpenAI 的 key 去打。值是加密後的字串，原樣複製即可（同一把加密金鑰）。
冪等：OpenAI 那格已有值就不動。
"""
import logging

_logger = logging.getLogger(__name__)

ASSEMBLYAI_PARAM = 'dobtor_meeting_minutes.transcription_api_key'
OPENAI_PARAM = 'dobtor_meeting_minutes.openai_api_key'


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s", (OPENAI_PARAM,))
    if cr.fetchone():
        return
    cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s", (ASSEMBLYAI_PARAM,))
    row = cr.fetchone()
    if not row or not row[0]:
        return
    cr.execute("SELECT DISTINCT transcription_provider FROM res_company")
    providers = {r[0] for r in cr.fetchall()}
    if 'api' not in providers:
        return
    cr.execute("""
        INSERT INTO ir_config_parameter (key, value, create_uid, write_uid, create_date, write_date)
        VALUES (%s, %s, 1, 1, now() at time zone 'UTC', now() at time zone 'UTC')
    """, (OPENAI_PARAM, row[0]))
    if 'assemblyai' not in providers:
        cr.execute("DELETE FROM ir_config_parameter WHERE key = %s", (ASSEMBLYAI_PARAM,))
        _logger.info('Moved shared transcription API key to the OpenAI slot')
    else:
        _logger.warning(
            'Shared transcription API key copied to the OpenAI slot; companies use both '
            'AssemblyAI and OpenAI — re-enter the correct key for each in Settings.')
