# -*- coding: utf-8 -*-
from odoo import models


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _default_groups(self):
        """新增的使用者預設是承辦人。

        原生用「範本使用者」的權限，各模組安裝時都把自己的管理員加進去，所以新帳號預設看得到全部機密案件、
        能刪除案件，也能匯出客戶資料。需要更多權限的人再逐項加上。
        """
        handler = self.env.ref('dobtor_land_administration_agent.group_land_user', raise_if_not_found=False)
        if not handler:
            return super()._default_groups()
        return self.env.ref('base.group_user').sudo() | handler.sudo()
