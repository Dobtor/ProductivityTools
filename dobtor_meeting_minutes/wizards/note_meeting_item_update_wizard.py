# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class NoteMeetingItemUpdateWizard(models.TransientModel):
    """會中更新追蹤事項：結案、延後（改期限）、改派（改負責人）。

    動作照既有權限寫回提報或待辦（例如截止日只有建立者可改），成功後在該筆留言
    「於 YYYY-MM-DD 會議（記錄標題）確認」並把會議記錄加入參考資料。
    """
    _name = 'note.meeting.item.update.wizard'
    _description = 'Update Tracking Item in Meeting'

    note_id = fields.Many2one('note.note', string='Meeting Minutes', required=True, readonly=True)
    activity_id = fields.Many2one('mail.activity', string='Report / To-do', required=True, readonly=True)
    mode = fields.Selection([
        ('close', 'Close Item'),
        ('postpone', 'Postpone'),
        ('reassign', 'Reassign'),
    ], string='Action', required=True, default='close')
    current_deadline = fields.Date(related='activity_id.date_deadline', string='Current Deadline')
    current_user_id = fields.Many2one(related='activity_id.user_id', string='Current Assignee')
    new_deadline = fields.Date(string='New Deadline')
    new_user_id = fields.Many2one('res.users', string='New Assignee', domain=[('share', '=', False)])
    comment = fields.Text(string='Remarks')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        ctx = self.env.context
        # 不用 default_* 帶入：那些 key 會流到結案時建立的下一筆待辦
        for key, fname in (('meeting_note_id', 'note_id'), ('meeting_activity_id', 'activity_id'),
                           ('meeting_item_mode', 'mode')):
            if ctx.get(key) and fname in fields_list:
                res[fname] = ctx[key]
        return res

    def action_confirm(self):
        self.ensure_one()
        note = self.note_id
        note._meeting_check_editable()
        act = self.activity_id.with_context(meeting_note_id=False, meeting_item_mode=False)
        if not act.active:
            raise UserError(_('This item is already closed.'))
        if self.mode == 'close':
            act._meeting_item_close(self.comment)
            change = _('closed')
        elif self.mode == 'postpone':
            if not self.new_deadline:
                raise UserError(_('Choose the new deadline.'))
            old = act.date_deadline
            act._meeting_item_postpone(self.new_deadline)
            change = _('deadline moved from %(old)s to %(new)s',
                       old=fields.Date.to_string(old) if old else '-',
                       new=fields.Date.to_string(self.new_deadline))
        else:
            if not self.new_user_id:
                raise UserError(_('Choose the new assignee.'))
            old_user = act.user_id
            if old_user == self.new_user_id:
                raise UserError(_('The new assignee is the same as the current assignee.'))
            act._meeting_item_reassign(self.new_user_id)
            change = _('reassigned from %(old)s to %(new)s',
                       old=old_user.name or _('Unassigned'), new=self.new_user_id.name)
        act._meeting_item_confirmed(note, change, self.comment)
        return {'type': 'ir.actions.act_window_close'}
