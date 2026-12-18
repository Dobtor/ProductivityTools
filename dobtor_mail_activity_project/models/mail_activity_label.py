# -*- coding: utf-8 -*-
from odoo import api, fields, models


class MailActivity(models.Model):
    """待辦卡片上的專案與任務名稱。"""
    _inherit = 'mail.activity'

    project_label = fields.Char(string='Project Label', compute='_compute_source_labels')
    step_label = fields.Char(string='Task Label', compute='_compute_source_labels')

    @api.depends('res_model', 'res_id', 'project_id')
    @api.depends_context('uid', 'lang', 'allowed_company_ids')
    def _compute_source_labels(self):
        """待辦屬於哪個專案的規則同 _progress_projects()：任務的專案、掛載的專案、專案欄位。

        待辦的負責人不一定看得到專案，所以名稱一律以目前使用者的權限取，看不到就留空。
        """
        Task, Project = self.env['project.task'], self.env['project.project']
        tasks = Task.browse([a.res_id for a in self if a.res_model == 'project.task' and a.res_id]).exists()
        # 只取編號來判斷歸屬，不取名稱
        task_project = {task.id: task.project_id.id for task in tasks.sudo()}
        project_of = {}
        for activity in self:
            if activity.res_model == 'project.project':
                project_of[activity] = activity.res_id
            else:
                task_id = activity.res_id if activity.res_model == 'project.task' else False
                project_of[activity] = task_project.get(task_id) or activity.sudo().project_id.id
        projects = Project.browse({pid for pid in project_of.values() if pid}).exists()._filtered_access('read')
        project_names = {project.id: project.display_name for project in projects}
        task_names = {task.id: task.name for task in tasks._filtered_access('read')}
        for activity in self:
            activity.project_label = project_names.get(project_of[activity], False)
            activity.step_label = (
                activity.res_model == 'project.task' and task_names.get(activity.res_id) or False)
