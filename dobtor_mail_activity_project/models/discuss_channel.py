# -*- coding: utf-8 -*-
"""對話連結專案：一個頻道可連結多個專案，LINE 一對一、群組與一般頻道都適用。"""
import re

from odoo import _, api, fields, models

# 會影響頻道說明那一行的專案欄位（project_ref 是專案編號，顯示名稱會用到）
PROJECT_LINE_FIELDS = {
    'name', 'project_ref', 'privacy_visibility', 'company_id', 'partner_id', 'channel_ids',
}


class DiscussChannel(models.Model):
    _inherit = 'discuss.channel'

    project_ids = fields.Many2many(
        'project.project', 'discuss_channel_project_rel', 'channel_id', 'project_id',
        string='Linked Projects', copy=False,
        help='Projects discussed here. The channel description lists them and is kept up to date.',
    )
    # 上次寫進說明的那一行：靠它找到要更新的部分，使用者寫的其他內容不動
    project_line = fields.Char(string='Linked Projects Line', readonly=True, copy=False)
    suggested_project_ids = fields.Many2many(
        'project.project', string='Suggested Projects', compute='_compute_suggested_project_ids',
        help='Ongoing projects of the only customer in this conversation.',
    )

    show_project_links = fields.Boolean(compute='_compute_show_project_links')

    @api.depends('project_ids')
    def _compute_show_project_links(self):
        """沒有使用專案類型、這個頻道也沒有連結時，頻道設定維持原樣。"""
        in_use = self.env['dobtor.project.type']._is_in_use()
        for channel in self:
            channel.show_project_links = in_use or bool(channel.project_ids)

    @api.depends('channel_member_ids.partner_id', 'project_ids')
    def _compute_suggested_project_ids(self):
        Project = self.env['project.project']
        for channel in self:
            customers = channel.channel_member_ids.partner_id.filtered('partner_share')
            if len(customers) != 1:
                channel.suggested_project_ids = Project
                continue
            projects = Project.search(
                channel._suggested_project_domain(customers), order='write_date desc, id desc')
            # 專案階段欄位只有開啟該功能的人能讀，用 sudo 判斷是否已結束
            channel.suggested_project_ids = projects.filtered(lambda p: not p.sudo().stage_id.fold)[:5]

    def _suggested_project_domain(self, customer):
        """客戶參與中的專案；由人確認後才連結。"""
        return [
            ('id', 'not in', self.project_ids.ids),
            '|', ('partner_id', 'child_of', customer.commercial_partner_id.ids),
            ('party_ids.partner_id', '=', customer.id),
        ]

    # ------------------------------------------------------------------
    # 說明中的「連結專案」那一行
    # ------------------------------------------------------------------
    def _describable_projects(self):
        """可以寫進說明的連結專案。

        說明是存在頻道上的純文字，每個成員看到的都一樣，不受專案權限管控，因此：
        - 僅受邀者可見的專案一律不寫（之後加入的成員、跟隨者異動都不會外洩）。
        - 其餘專案要每位內部成員都能讀；外部成員（客戶）只能是該專案自己的客戶。
        - 對外公開的頻道不寫。
        不寫的專案仍在「連結專案」欄位，那裡依各人的專案權限顯示。
        """
        self.ensure_one()
        channel = self.sudo()
        projects = channel.project_ids.filtered(lambda p: p.privacy_visibility != 'followers').sorted('id')
        if channel.channel_type == 'channel':
            group = (channel.parent_channel_id or channel).group_public_id
            if self.env.ref('base.group_user') not in group | group.trans_implied_ids:
                return projects.browse()
        for user in channel.channel_member_ids.partner_id.user_ids | self.env.user:
            if user._is_superuser() or not projects:
                continue
            if user._is_internal():
                readable = projects.with_user(user).with_context(
                    allowed_company_ids=user.company_ids.ids)._filtered_access('read')
                projects = projects.browse(readable.ids)
            else:
                owner = user.partner_id.commercial_partner_id
                projects = projects.filtered(
                    lambda p, owner=owner: p.partner_id.commercial_partner_id == owner)
        return projects

    def _refresh_project_line(self):
        """連結或專案名稱變更後，只更新說明中的那一行。"""
        for channel in self.sudo():
            old = channel.project_line
            if not old and not channel.project_ids:
                continue
            projects = channel._describable_projects()
            line = channel._project_line_text(projects) if projects else False
            description = self._replace_project_line(channel.description or '', old, line)
            if description != (channel.description or '') or line != old:
                channel.with_context(skip_project_line=True).write({
                    'description': description, 'project_line': line,
                })
        # 上面用 sudo 讀過連結，快取不能留給受權限限制的讀取
        self.invalidate_recordset(['project_ids'])

    @api.model
    def _project_line_text(self, projects):
        """說明那一行的文字；用語不同的模組覆寫這裡。"""
        return _("Linked projects: %(projects)s", projects=", ".join(projects.mapped('display_name')))

    @api.model
    def _replace_project_line(self, description, old, new):
        if old and old not in description:
            # 使用者改過那一行的內容：依開頭的標籤認出它
            label = re.match(r'[^:：]+[:：]', old)
            found = label and re.search(re.escape(label.group()) + r'[^\n]*', description)
            old = found and found.group()
        if old and new:
            return description.replace(old, new, 1)
        if old:
            return re.sub(r'[ \t]*\n?' + re.escape(old), '', description, count=1).strip()
        # 對話上方的說明是單行輸入框，會把換行吃掉；換行前留一個空格才不會黏在一起
        return "%s \n%s" % (description.rstrip(), new) if new and description.strip() else new or description

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        channels = super().create(vals_list)
        linked = channels.filtered(lambda c: c.sudo().project_ids)
        if linked:
            linked._check_linked_projects(linked.sudo().project_ids)
            linked._refresh_project_line()
        return channels

    def write(self, vals):
        if self.env.context.get('skip_project_line') or not {'project_ids', 'description'} & set(vals):
            return super().write(vals)
        before = {channel: channel.sudo().project_ids for channel in self}
        res = super().write(vals)
        if 'project_ids' in vals:
            for channel in self:
                channel._check_linked_projects(channel.sudo().project_ids - before[channel])
        self._refresh_project_line()
        return res

    def _check_linked_projects(self, projects):
        """只能連結自己看得到的專案，否則可藉編號從說明讀到名稱。"""
        projects.with_env(self.env).check_access('read')

    def _linked_projects_for_todo(self):
        """由訊息建立待辦時可選的專案：自己看得到的，進行中的排前面（預設第一個）。"""
        self.ensure_one()
        # 討論串沒有自己的連結時，用上層頻道的
        channel = self.sudo()
        linked = channel.project_ids or channel.parent_channel_id.project_ids
        return linked.with_env(self.env)._filtered_access('read').sorted(
            lambda project: (project._progress_state() == 'closed', project.id))

    def action_open_discuss(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'mail.action_discuss',
            'params': {'active_id': 'discuss.channel_%d' % self.id},
        }


class DiscussChannelMember(models.Model):
    _inherit = 'discuss.channel.member'

    @api.model_create_multi
    def create(self, vals_list):
        members = super().create(vals_list)
        # 新成員可能看不到某些已寫在說明裡的專案
        members.sudo().channel_id.filtered('project_ids').with_env(self.env)._refresh_project_line()
        return members


class ProjectProject(models.Model):
    _inherit = 'project.project'

    channel_ids = fields.Many2many(
        'discuss.channel', 'discuss_channel_project_rel', 'project_id', 'channel_id',
        string='Conversations', copy=False,
    )
    channel_count = fields.Integer(string='Conversation Count', compute='_compute_channel_count')

    @api.depends('channel_ids')
    @api.depends_context('uid')
    def _compute_channel_count(self):
        for project in self:
            project.channel_count = len(project.channel_ids._filtered_access('read'))

    @api.model_create_multi
    def create(self, vals_list):
        projects = super().create(vals_list)
        projects._update_channel_links(self.env['discuss.channel'])
        return projects

    def write(self, vals):
        if not PROJECT_LINE_FIELDS & set(vals):
            return super().write(vals)
        before = self.sudo().channel_ids
        res = super().write(vals)
        self._update_channel_links(before)
        return res

    def unlink(self):
        channels = self.sudo().channel_ids.with_env(self.env)
        res = super().unlink()
        channels._refresh_project_line()
        return res

    def _update_channel_links(self, before):
        after = self.sudo().channel_ids
        if before | after:
            # 只能連結自己看得到的對話
            (after - before).with_env(self.env).check_access('read')
            (before | after).with_env(self.env)._refresh_project_line()
            self.invalidate_recordset(['channel_ids'])

    def action_open_channels(self):
        """一個對話直接開啟，多個先列出來選。"""
        self.ensure_one()
        channels = self.channel_ids._filtered_access('read')
        if len(channels) == 1:
            return channels.action_open_discuss()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Conversations'),
            'res_model': 'discuss.channel',
            'views': [(self.env.ref('dobtor_mail_activity_project.discuss_channel_view_list_project').id, 'list'),
                      (False, 'form')],
            'domain': [('id', 'in', channels.ids)],
        }

    def action_link_channel(self):
        """頻道設定中「建議的專案」的連結按鈕。"""
        channel = self.env['discuss.channel'].browse(self.env.context.get('link_channel_id')).exists()
        if channel:
            channel.write({'project_ids': [fields.Command.link(project.id) for project in self]})
        return True
