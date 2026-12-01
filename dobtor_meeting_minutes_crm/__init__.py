# -*- coding: utf-8 -*-
from . import models


def _post_init_hook(env):
    """既有會議記錄：商機（新欄位，安裝時已算好）帶出後，專案改以商機的專案重算。"""
    notes = env['note.note'].with_context(active_test=False).search(
        [('note_type', '=', 'meeting'), ('lead_id', '!=', False)])
    if notes:
        env.add_to_compute(notes._fields['project_id'], notes)
        notes.flush_recordset(['project_id'])
