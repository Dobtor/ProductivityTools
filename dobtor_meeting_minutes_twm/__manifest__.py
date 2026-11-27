# -*- coding: utf-8 -*-
{
    'name': 'Meeting Minutes: Taiwan Mobile ASR',
    'version': '18.0.1.0.0',
    'category': 'Productivity',
    'summary': '會議記錄改用台灣大哥大 ASR：語音轉文字與會議摘要服務商',
    'description': """
Meeting Minutes — Taiwan Mobile ASR
===================================
把台灣大哥大的 ASR 服務接到會議記錄的兩個可切換服務商選單：

* 語音轉文字：「台灣大 ASR」（上傳音檔 → 輪詢任務 → 取回含時間的逐字稿段落）
* 會議摘要：「台灣大摘要」（逐字稿＋摘要範本 → 台灣大摘要 API）

帳號與連線由 *dobtor_twm_speech* 提供；兩個模組都裝了就自動安裝本模組。
解除安裝時，選著台灣大的公司自動退回預設（辨識退回 AssemblyAI、摘要退回不啟用）。

注意：

* 必須指定「檔案辨識」用的模型：POC 的預設模型 myvoca 是即時辨識專用，
  不指定會辨識失敗。帳號頁的「List Models」會標出哪些模型可用。
* 說話者標示：台灣大回傳的 speaker_1、speaker_2… 直接帶進逐字稿。
* 瀏覽器錄音的 webm 台灣大可直接辨識（2026-11 POC 實測），預設不轉檔；
  如需轉成 16kHz 單聲道 wav，開啟「Convert Audio to WAV」（需主機有 ffmpeg）。
* 會議摘要：台灣大 File inference API V3.4 開發應用版已無摘要 API，POC 主機也沒有；
  選「台灣大摘要」會得到設定錯誤，需另向台灣大申請。
    """,
    'author': 'Dobtor S.I.',
    'website': 'https://www.dobtor.com',
    'depends': [
        'dobtor_meeting_minutes',
        'dobtor_twm_speech',
    ],
    'data': [
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
    'auto_install': True,
    'application': False,
    'license': 'OPL-1',
}
