# -*- coding: utf-8 -*-
"""「待辦週轉換」原本每週執行一次、只在週一處理，而執行日由安裝當天決定，多數資料庫永遠碰不到週一。
改成每天執行；排程是 noupdate，資料檔改了不會套用到既有資料庫，所以在這裡改。"""
from datetime import datetime, timedelta

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    cron = api.Environment(cr, SUPERUSER_ID, {}).ref(
        'dobtor_mail_activity.ir_cron_weekly_transition', raise_if_not_found=False)
    if not cron or (cron.interval_number, cron.interval_type) != (1, 'weeks'):
        return  # 客戶自己調過的不動
    nextcall = datetime.utcnow().replace(hour=16, minute=15, second=0, microsecond=0)
    if nextcall <= datetime.utcnow():
        nextcall += timedelta(days=1)
    cron.write({'interval_type': 'days', 'nextcall': nextcall})
