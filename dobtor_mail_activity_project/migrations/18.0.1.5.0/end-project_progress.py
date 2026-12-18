# -*- coding: utf-8 -*-
"""全部模組載入後，把既有專案的下一步與需要處理再算一次。

欄位建立時（本模組載入當下）已經算過，但那時甘特圖、服務支援可能還沒載入：
分不出預定完成日與提報，算出來的值會不對。
"""
from odoo import SUPERUSER_ID, api
from odoo.tools import split_every


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Project = env['project.project'].with_context(active_test=False)
    for ids in split_every(1000, Project.search([], order='id').ids):
        projects = Project.browse(ids)
        env.add_to_compute(Project._fields['last_movement_date'], projects)
        projects._recompute_recordset(['last_movement_date'])
        projects._refresh_progress()
        env.invalidate_all()
