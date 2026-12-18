# -*- coding: utf-8 -*-
from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError


class CrmLead(models.Model):
    """商機（諮詢）的關係人與立案。

    沒有自己的專案時用 party_ids；有了專案（共用的售前專案不算）就改看 project_party_ids，
    也就是專案上的同一份。
    """
    _inherit = 'crm.lead'

    project_type_id = fields.Many2one(
        'dobtor.project.type', string='Project Type', ondelete='restrict', index=True, tracking=True)
    # 已掛到專案的列不算：解除專案後，舊專案的關係人不可在這裡看到或刪除
    party_ids = fields.One2many(
        'project.party', 'lead_id', string='Related Parties', domain=[('project_id', '=', False)])
    # 不用 related：related 以 sudo 取值，會帶出看不到的列，寫回既有列也可能遺失
    project_party_ids = fields.One2many(
        'project.party', string='Project Related Parties', readonly=False,
        compute='_compute_project_party_ids')
    has_project = fields.Boolean(string='Has Own Project', compute='_compute_has_project')
    show_party_fields = fields.Boolean(compute='_compute_show_party_fields')

    @api.depends('project_id')
    def _compute_has_project(self):
        for lead in self:
            lead.has_project = bool(lead.project_id) and not lead.project_is_shared

    @api.depends('project_id', 'project_id.party_ids')
    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_project_party_ids(self):
        for lead in self:
            project = lead.project_id._origin if lead.has_project else False
            # 依使用者權限搜尋：看不到專案的人，也看不到專案上的關係人
            lead.project_party_ids = self.env['project.party'].search(
                [('project_id', '=', project.id)]) if project else False

    @api.depends('project_type_id', 'party_ids', 'project_party_ids')
    def _compute_show_party_fields(self):
        """沒有建立專案類型、也沒有相關資料時，商機表單維持原樣。"""
        has_type = self.env['dobtor.project.type']._is_in_use()
        for lead in self:
            lead.show_party_fields = has_type or bool(
                lead.project_type_id or lead.party_ids or lead.project_party_ids)

    # ------------------------------------------------------------------ 存檔
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_party_commands(vals.get('party_ids'))
        commands = [vals.get('project_party_ids') for vals in vals_list]
        leads = super().create([
            {name: value for name, value in vals.items() if name != 'project_party_ids'}
            for vals in vals_list])
        for lead, lead_commands in zip(leads, commands):
            lead._apply_party_commands(lead_commands)
        leads._sync_parties()
        return leads

    def copy_data(self, default=None):
        """複製的是新的諮詢：不可接到舊案，否則新客戶會被加進舊案。共用的售前專案照舊保留。
        沒有使用專案類型與關係人的公司維持原本的做法：沿用同一個專案。"""
        vals_list = super().copy_data(default=default)
        for lead, vals in zip(self, vals_list):
            if 'project_id' not in (default or {}) and lead.has_project and lead._uses_parties():
                vals['project_id'] = False
        return vals_list

    def write(self, vals):
        commands = vals.get('project_party_ids')
        if 'project_party_ids' in vals:
            vals = {name: value for name, value in vals.items() if name != 'project_party_ids'}
        self._check_party_commands(vals.get('party_ids'))
        res = super().write(vals)
        # 先套用使用者填的，再補委任人；順序相反時，同一次存檔加了同一個人就會重複
        for lead in self if commands else ():
            lead._apply_party_commands(commands)
        if 'project_id' in vals:
            self._move_open_todos()
        if 'project_id' in vals or vals.get('partner_id') or vals.get('project_type_id'):
            self._sync_parties()
        return res

    def _check_party_commands(self, commands):
        """party_ids 只能動還沒掛到專案的列。直接送舊專案的列編號時要擋下。"""
        ids = [command[1] for command in commands or []
               if command[0] in (Command.UPDATE, Command.DELETE, Command.UNLINK, Command.LINK)]
        if not ids:
            return
        projects = self.env['project.party'].sudo().browse(ids).exists().project_id
        if projects - self.sudo().filtered('has_project').project_id:
            raise UserError(_("This related party no longer belongs to the project. Reload the page."))

    def unlink(self):
        # 沒有專案的列只屬於這筆商機；已在專案的列留下（ondelete='set null'）
        self.env['project.party'].sudo().search(
            [('lead_id', 'in', self.ids), ('project_id', '=', False)]).unlink()
        return super().unlink()

    def _party_rows(self):
        """目前適用的關係人：有自己的專案時是專案的，否則是還沒掛到專案的。"""
        self.ensure_one()
        lead = self.sudo()
        if lead.has_project:
            return lead.project_id.party_ids
        return self.env['project.party'].sudo().search(
            [('lead_id', '=', self.id), ('project_id', '=', False)])

    def _uses_parties(self):
        """這筆商機是否適用關係人的做法：公司使用專案類型，或這筆（含它的專案）已經有相關資料。

        類型全部停用後仍要看既有資料，否則用過的舊案會失去保護。既有客戶兩者都沒有，行為不變。
        """
        self.ensure_one()
        return (self.env['dobtor.project.type']._is_in_use()
                or bool(self.sudo().project_type_id or self._party_rows()))

    def _filtered_syncable(self):
        """可以同步的商機：還沒有自己的專案，或使用者看得到那個專案。

        同步以 sudo 寫入，所以要先確認；否則改自己諮詢的客戶，就能改到看不到的專案。
        """
        projects = self.sudo().filtered('has_project').project_id.with_env(self.env)
        hidden = projects - projects._filtered_access('read')
        return self.filtered(lambda lead: lead.sudo().project_id not in hidden)

    def _move_open_todos(self):
        """有了自己的專案：還沒有專案的未完成待辦跟過去，才會成為專案的下一步。

        原本掛在舊專案的待辦與工時由 _migrate_lead_timesheets 處理。
        沒有使用專案類型與關係人的公司維持原本的做法：專案空白的待辦不動。
        """
        Activity = self.env['mail.activity'].sudo()
        for lead in self._filtered_syncable().sudo().filtered(lambda l: l.has_project and l._uses_parties()):
            Activity.search([('lead_id', '=', lead.id), ('project_id', '=', False)]
                            + Activity._project_todo_domain()).write({'project_id': lead.project_id.id})

    def _sync_parties(self):
        """掛到專案、確保有客戶。沒有使用專案類型與關係人的公司不做任何事。"""
        self._attach_parties()
        for lead in self._filtered_syncable():
            if lead.partner_id and lead._uses_parties():
                self.env['project.party']._ensure_client(lead._party_rows(), lead.partner_id, {
                    'lead_id': lead.id,
                    'project_id': lead.project_id.id if lead.has_project else False})

    def _attach_parties(self):
        """有自己的專案時，把關係人與類型帶過去；相同聯絡人與角色併入。

        sudo：回填專案的人（例如確認訂單的業務）看得到專案，但不一定有修改的權限。
        """
        for lead in self._filtered_syncable().sudo().filtered('has_project'):
            project = lead.project_id
            for party in lead.party_ids.filtered(lambda row: not row.project_id):
                same = project.party_ids.filtered(
                    lambda row: party.partner_id and row.partner_id == party.partner_id
                    and row.role_id == party.role_id)
                if same:
                    same._absorb(party)
                else:
                    party.project_id = project
            # 最後才帶類型：專案一有類型就會補委任人，要先把既有的列搬過去才不會重複
            if lead.project_type_id and not project.project_type_id:
                project.project_type_id = lead.project_type_id

    def _apply_party_commands(self, commands):
        """把商機上的新增、修改、刪除直接寫到專案的關係人（以使用者本人的權限）。"""
        self.ensure_one()
        Party = self.env['project.party']
        rows = self._party_rows()
        project = self.project_id if self.has_project else self.project_id.browse()
        for command in commands or []:
            if command[0] == Command.CREATE:
                Party.create({**command[2], 'lead_id': self.id, 'project_id': project.id})
                continue
            if command[0] in (Command.UPDATE, Command.DELETE, Command.UNLINK):
                party = Party.browse(command[1])
                if party not in rows:
                    raise UserError(_("This related party no longer belongs to the project. Reload the page."))
                if command[0] == Command.UPDATE:
                    party.write(command[2])
                else:
                    party.unlink()
            elif command[0] == Command.CLEAR:
                self.project_party_ids.unlink()
            elif command[0] == Command.SET:
                (self.project_party_ids - Party.browse(command[2])).unlink()

    # ------------------------------------------------------------------ 合併商機
    def _merge_get_fields(self):
        return (*super()._merge_get_fields(), 'project_type_id')

    def _merge_dependences(self, opportunities):
        super()._merge_dependences(opportunities)
        # 含已掛到專案的列，來源也要改成合併後的商機
        for party in self.env['project.party'].sudo().search([('lead_id', 'in', opportunities.ids)]):
            same = self.sudo().party_ids.filtered(
                lambda row: party.partner_id and not party.project_id and not row.project_id
                and row.partner_id == party.partner_id and row.role_id == party.role_id)
            if same:
                same._absorb(party)
            else:
                if party.is_main and not party.project_id and self._party_rows().filtered('is_main'):
                    party.is_main = False
                party.lead_id = self
        self._attach_parties()

    # ------------------------------------------------------------------ 立案
    def action_engage(self):
        """客戶委任，立案。已立案時只開啟專案，不重複建立。"""
        self.ensure_one()
        if self.has_project:
            return self._get_open_project_action()
        missing = [self._fields[name]._description_string(self.env)
                   for name in ('partner_id', 'project_type_id') if not self[name]]
        if missing:
            raise UserError(_("Fill in these fields before creating the project: %(fields)s",
                              fields=', '.join(missing)))
        self.action_create_project_from_lead()
        # 負責人原生會帶入目前使用者；留空等主管指派
        self.project_id.write({'project_type_id': self.project_type_id.id, 'user_id': False})
        # 沒有「已成交」階段時 action_set_won 會把階段清空，所以先確認有
        if not (self.active and self.stage_id.is_won) and self._stage_find(
                domain=[('is_won', '=', True)], limit=1):
            self.action_set_won()
        return self._get_open_project_action()

    def _get_open_project_action(self):
        """開啟這筆商機的專案。要改用其他專案表單時，覆寫 project.project 的同名方法即可。"""
        self.ensure_one()
        return self.project_id._get_open_project_action()

    def _get_open_lead_action(self):
        """開啟商機表單。要改用其他表單的模組覆寫這裡。"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Inquiry'),
            'res_model': 'crm.lead',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }
