# -*- coding: utf-8 -*-
"""Activity set-up templates (industry templates) loaded from the To-Do settings.

Each activity module adds its own part by overriding ``_dobtor_activity_template_load``
(call super first): this module offers the entry point, dobtor_helpdesk loads the state
flow, types and progress, dobtor_mail_activity_crm the opportunity stages,
dobtor_mail_activity_project the project stages, task stages and activity plans.
A template only adds what is missing (matched by name) and never overwrites existing data.
"""
from odoo import _, api, fields, models


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _dobtor_activity_template_options(self):
        return [('software', _('Software Projects'))]

    @api.model
    def _dobtor_activity_template_load(self, code):
        """Load template ``code``; returns the list of loaded parts (for the log message)."""
        return []


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    dobtor_activity_template = fields.Selection(
        selection=lambda self: self.env['mail.activity']._dobtor_activity_template_options(),
        string='Load Template',
        config_parameter='dobtor_mail_activity.activity_template',
        help='Choose an industry template and save to load it. Missing data is added and existing settings are kept; '
             'options an ownership does not use are hidden from it when no to-do uses them. '
             'Clearing the choice keeps the loaded data.')

    def set_values(self):
        ICP = self.env['ir.config_parameter'].sudo()
        before = ICP.get_param('dobtor_mail_activity.activity_template') or False
        super().set_values()
        for settings in self:
            code = settings.dobtor_activity_template
            if code and code != before:
                self.env['mail.activity'].sudo()._dobtor_activity_template_load(code)
