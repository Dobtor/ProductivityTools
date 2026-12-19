# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api

from odoo.addons.dobtor_land_administration_agent.hooks import archive_native_lost_reasons


def migrate(cr, version):
    """未委任原因只留地政的；全新安裝由 post_init_hook 處理。"""
    archive_native_lost_reasons(api.Environment(cr, SUPERUSER_ID, {}))
