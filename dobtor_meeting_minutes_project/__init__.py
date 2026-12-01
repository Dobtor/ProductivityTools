# -*- coding: utf-8 -*-
from . import models


def _post_init_hook(env):
    """筆記（note.note）的待辦關聯設定補上專案欄位：關聯文件是會議記錄的待辦，
    關聯圖與「由文件反推專案」就會用會議記錄的專案。不覆蓋手改值。"""
    config = env['mail.activity.transfer.config'].with_context(active_test=False).search(
        [('model', '=', 'note.note')], limit=1)
    if config and not config.project_field:
        config.project_field = 'project_id'
