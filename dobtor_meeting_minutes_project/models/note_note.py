# -*- coding: utf-8 -*-
from odoo import api, fields, models


class NoteNote(models.Model):
    """會議記錄 × 專案

    project_id：會議記錄所屬專案。預設＝第一個「有進行中專案」的客戶公司的專案
    （客戶公司依清單順序；同一客戶有多個專案時取未封存、不在摺疊（完成）階段、
    最近更新的那個）。可在會議記錄上改，這份會議記錄之後建立的待辦都用它。
    客戶公司變動時重算（會蓋掉手動調整）。
    dobtor_meeting_minutes_crm 覆寫 _meeting_default_project：商機的專案優先。
    """
    _inherit = 'note.note'

    project_id = fields.Many2one(
        'project.project', string='Project',
        compute='_compute_project_id', store=True, readonly=False,
        index='btree_not_null', ondelete='set null',
        help='Project of this meeting. To-dos created from the meeting minutes get it '
             '(and its customer). Defaults to the project of the first customer company.')

    @api.depends('note_type', 'customer_partner_ids')
    def _compute_project_id(self):
        for note in self:
            note.project_id = note._meeting_default_project()

    def _meeting_default_project(self):
        self.ensure_one()
        Project = self.env['project.project']
        if self.note_type != 'meeting':
            return Project
        company = (self.company_id or self.env.company)._origin
        # onchange 時 customer_partner_ids 是 NewId，搜尋條件要用實際 id
        for customer in self.customer_partner_ids._origin:
            project = Project.search([
                ('partner_id', 'child_of', customer.commercial_partner_id.id),
                ('company_id', 'in', [False, company.id]),
                '|', ('stage_id', '=', False), ('stage_id.fold', '=', False),
            ], order='write_date desc, id desc', limit=1)
            if project:
                return project
        return Project

    # ===== 追蹤事項：這個專案進行中的提報與待辦也列入 =====
    def _meeting_tracking_domains(self):
        domains = super()._meeting_tracking_domains()
        if self.project_id:
            domains.append([('project_id', '=', self.project_id._origin.id)])
        return domains

    def _meeting_previous_domains(self):
        domains = super()._meeting_previous_domains()
        if self.project_id:
            domains.append([('project_id', '=', self.project_id._origin.id)])
        return domains

    @api.depends('project_id')
    def _compute_meeting_tracking(self):
        return super()._compute_meeting_tracking()
