# -*- coding: utf-8 -*-
"""舊版套用範本沒有寫計劃工期，步驟一被推遲就變成一天。把還沒完成的步驟補成和目前日期一致。

已經被推遲、完成日變成一天的步驟，原本的天數沒有留下來，無法還原。
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Task = env['project.task']
    if 'plan_duration' not in Task._fields:
        return
    steps = Task.search([
        ('activity_plan_id', '!=', False), ('parent_id', '=', False), ('project_id', '!=', False),
        ('date_start', '!=', False), ('date_end', '!=', False), ('state', 'not in', ('1_done', '1_canceled'))])
    for step in steps.filtered(lambda task: not task.child_ids):
        hours = step.project_id._step_work_hours(step.date_start, step.date_end)
        if hours and abs(hours - (step.plan_duration or 0.0)) > 0.01:
            # 沒有改日期，不會觸發排程
            step.write({'plan_duration': hours})
