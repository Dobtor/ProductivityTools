# -*- coding: utf-8 -*-
"""步驟（專案第一層任務）與交辦範本的關聯；套用、完成步驟的動作由 4.4、4.5 補上。"""
from odoo import fields, models


class ProjectTask(models.Model):
    _inherit = 'project.task'

    activity_plan_id = fields.Many2one(
        'mail.activity.plan', string='To-do Template', domain="[('res_model', '=', 'project.task')]",
        help='To-dos created for this step.')
    step_started = fields.Boolean(string='Step Started', copy=False)
    todo_applied = fields.Boolean(string='To-do Template Applied', copy=False)
    todo_auto = fields.Boolean(
        string='Apply Automatically', default=True,
        help='Create the to-dos of the template when the previous step is completed.')
