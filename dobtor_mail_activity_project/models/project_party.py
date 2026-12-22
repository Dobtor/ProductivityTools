# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.osv import expression


class DobtorProjectTypeCategory(models.Model):
    """專案類型的分類，例如「A 買賣」。代碼、名稱、順序都在畫面上維護。"""
    _name = 'dobtor.project.type.category'
    _description = 'Project Type Category'
    _order = 'sequence, code, id'
    _rec_names_search = ['code', 'name']

    code = fields.Char(help='Short code shown before the name, for example A.')
    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    type_ids = fields.One2many('dobtor.project.type', 'category_id', string='Types')
    type_count = fields.Integer(string='Type Count', compute='_compute_type_count')

    _sql_constraints = [
        ('code_uniq', 'unique(code)', 'This category code is already used.'),
    ]

    @api.model
    def _search_display_name(self, operator, value):
        """顯示名稱是「代碼 名稱」：整串輸入（例如「A 買賣」）也找得到。"""
        domain = super()._search_display_name(operator, value)
        if operator in ('ilike', '=ilike', '=') and isinstance(value, str) and ' ' in value.strip():
            code, name = value.strip().split(' ', 1)
            domain = expression.OR([domain, [('code', '=ilike', code), ('name', operator, name.strip())]])
        return domain

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for category in self:
            category.display_name = ' '.join(part for part in (category.code, category.name) if part)

    def _compute_type_count(self):
        counts = dict(self.env['dobtor.project.type']._read_group(
            [('category_id', 'in', self.ids)], ['category_id'], ['__count']))
        for category in self:
            category.type_count = counts.get(category._origin, 0)


class DobtorProjectType(models.Model):
    _name = 'dobtor.project.type'
    _description = 'Project Type'
    _order = 'category_sequence, sequence, id'
    # 輸入分類的代碼或名稱也找得到，例如「A」或「買賣移轉」
    _rec_names_search = ['name', 'category_id']

    name = fields.Char(required=True, translate=True)
    category_id = fields.Many2one(
        'dobtor.project.type.category', string='Category', index=True, ondelete='restrict',
        help="Types in the same category can use each other's step templates.")
    category_sequence = fields.Integer(related='category_id.sequence', store=True, string='Category Sequence')
    # 分類的顯示名稱（代碼＋名稱），給清單分組與既有讀取用
    group_name = fields.Char(string='Category Name', related='category_id.display_name')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    role_ids = fields.Many2many(
        'project.party.role', string='Common Roles',
        help="Only a hint: other roles can still be used on the project.")
    project_count = fields.Integer(string='Projects', compute='_compute_project_count')

    @api.model
    def _is_in_use(self):
        """公司有沒有啟用中的專案類型。沒有的話，相關的欄位與按鈕都不出現，既有客戶的畫面不變。"""
        return bool(self.sudo().search_count([('active', '=', True)], limit=1))

    @api.depends_context('uid', 'allowed_company_ids')
    def _compute_project_count(self):
        # 不用 sudo：數量也不可透露看不到的專案
        counts = dict(self.env['project.project']._read_group(
            [('project_type_id', 'in', self.ids)], ['project_type_id'], ['__count']))
        for project_type in self:
            project_type.project_count = counts.get(project_type._origin, 0)


class ProjectPartyRole(models.Model):
    _name = 'project.party.role'
    _description = 'Related Party Role'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(
        string='Technical Code', copy=False,
        help="Used by the program to recognize the role, whatever its name. The customer role is \"client\".")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_used(self):
        # sudo：看不到的專案在用也不可刪
        used = self.env['project.party'].sudo().search([('role_id', 'in', self.ids)]).role_id
        if used:
            raise UserError(_(
                "These roles are already in use and cannot be deleted. Archive them instead: %(roles)s",
                roles=', '.join(used.mapped('name'))))


class ProjectParty(models.Model):
    """專案的關係人。

    來源（專案）不設 required：CRM 橋接模組會加 lead_id，諮詢階段還沒有專案。
    擴充時覆寫 _has_source()、_get_source()、_compute_source_labels()、_absorb()，並加上自己的記錄規則
    （見 security/party_security.xml）。
    """
    _name = 'project.party'
    _description = 'Related Party'
    _order = 'sequence, id'
    _rec_names_search = ['partner_id', 'contact_name']

    sequence = fields.Integer(default=10)
    project_id = fields.Many2one('project.project', string='Project', ondelete='cascade', index=True)
    partner_id = fields.Many2one('res.partner', string='Name / Company', ondelete='restrict', index=True)
    contact_name = fields.Char(string='Name Only', help="Use it when you do not want to create a contact yet.")
    role_id = fields.Many2one(
        'project.party.role', string='Role', required=True, ondelete='restrict', index=True)
    note = fields.Char(string='Remarks')
    is_main = fields.Boolean(string='Main Contact', help="Only one person: ticking a new one clears the previous one.")
    phone = fields.Char(related='partner_id.phone', string='Phone')
    project_type_id = fields.Many2one(
        'dobtor.project.type', string='Project Type', compute='_compute_source_values', store=True)
    user_id = fields.Many2one(
        'res.users', string='Responsible', compute='_compute_source_values', store=True)
    display_source = fields.Char(string='Project Name', compute='_compute_source_labels')
    source_ref = fields.Char(string='Project Number', compute='_compute_source_labels')
    stage_label = fields.Char(string='Stage', compute='_compute_source_labels')
    # 只供分組；畫面顯示一律用 stage_label（會過濾看不到的專案）
    project_stage_id = fields.Many2one(
        'project.project.stage', string='Project Stage', compute='_compute_source_values', store=True,
        groups='project.group_project_stages')

    _sql_constraints = [
        ('project_partner_role_uniq', 'unique(project_id, partner_id, role_id)',
         'This person already has the same role in this project. Choose another role or remove the duplicate line.'),
    ]

    # ------------------------------------------------------------------ 來源
    def _has_source(self):
        """是否有來源。CRM 擴充為專案或諮詢其中之一。"""
        self.ensure_one()
        return bool(self.project_id)

    def _get_source(self):
        """案由、負責人與「一案一位主要聯絡人」所依據的紀錄。CRM 擴充為沒有專案時取諮詢。"""
        self.ensure_one()
        return self.project_id

    @api.depends('project_id.project_type_id', 'project_id.user_id', 'project_id.stage_id')
    def _compute_source_values(self):
        for party in self:
            source = party._get_readable_source()
            party.project_type_id = source.project_type_id if source else False
            party.user_id = source.user_id if source else False
            party.project_stage_id = source.stage_id if source and source._name == 'project.project' else False

    def _get_readable_source(self):
        """存檔的列一律取來源的值（讀取時由記錄規則限制）；表單試算還沒存檔，
        而儲存欄位是以 sudo 計算，任何人填入專案編號就拿得到值，所以這時要看使用者本人的權限。"""
        source = self._get_source()
        if source and source._origin and not isinstance(self.id, int):
            if not source._origin.sudo(False)._filtered_access('read'):
                return source.browse()
        return source

    @api.depends('project_id.display_name', 'project_id.project_ref', 'project_id.stage_id.name')
    @api.depends_context('uid', 'lang', 'allowed_company_ids')
    def _compute_source_labels(self):
        # 不可用 sudo，否則會露出看不到的專案。CRM 加入 lead_id 後，看得到列不代表看得到專案，
        # 所以這裡要自己過濾，看不到就留空。
        show_stage = self.env.user.has_group('project.group_project_stages')
        visible = self.project_id._filtered_access('read')
        for party in self:
            project = party.project_id if party.project_id in visible else visible.browse()
            party.display_source = project.display_name or False
            party.source_ref = project.project_ref or False
            party.stage_label = project.stage_id.name if project and show_stage else False

    @api.depends('partner_id.display_name', 'contact_name')
    def _compute_display_name(self):
        for party in self:
            party.display_name = party.partner_id.display_name or party.contact_name or ''

    # ------------------------------------------------------------------ 檢查
    # role_id 必填，所以新增時一定會進來（constrains 只在 vals 有列出的欄位時觸發）
    @api.constrains('role_id', 'project_id', 'partner_id', 'contact_name')
    def _check_party(self):
        for party in self:
            if not party._has_source():
                raise ValidationError(_("A related party must be linked to a project."))
            if not party.partner_id and not (party.contact_name or '').strip():
                raise ValidationError(_("Choose a contact or enter a name for each related party."))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_source_access('project_id', vals_list)
        parties = super().create(vals_list)
        parties.filtered('is_main')._clear_other_main()
        return parties

    def write(self, vals):
        self._check_source_access('project_id', [vals])
        res = super().write(vals)
        if vals.get('is_main'):
            self._clear_other_main()
        elif vals.get('project_id'):
            # 只是搬到另一個專案：對方已有主要聯絡人時，以對方為準
            self.filtered('is_main')._yield_to_existing_main()
        return res

    @api.model
    def _check_source_access(self, field_name, vals_list):
        """不可把列放進自己看不到的來源。

        原生 write 只在寫入前檢查規則，而且列也可能因為來源諮詢而看得到，所以直接查來源的權限；
        在寫入前查，重複的訊息才不會透露看不到的專案裡有誰。
        """
        ids = {vals[field_name] for vals in vals_list if vals.get(field_name)}
        if ids:
            self.env[self._fields[field_name].comodel_name].browse(ids).check_access('read')

    def _other_main(self):
        """同一來源的其他主要聯絡人。sudo：一案一位不因權限而異。"""
        self.ensure_one()
        source = self._get_source()
        return source.sudo().party_ids.filtered('is_main') - self.sudo() if source else self.sudo().browse()

    def _clear_other_main(self):
        # 由後往前處理，同一批勾了好幾位時以最後一位為準
        for party in reversed(self):
            if party.is_main:
                party._other_main().write({'is_main': False})

    def _yield_to_existing_main(self):
        for party in self:
            if party._other_main():
                party.is_main = False

    # ------------------------------------------------------------------ 併入與自動加入
    def _absorb(self, duplicates):
        """把重複的列（同一個人、同一角色）併入這一列，保留說明與主要聯絡人。"""
        self.ensure_one()
        if not duplicates:
            return
        notes = list(dict.fromkeys(filter(None, (self | duplicates).mapped('note'))))
        was_main = any(duplicates.mapped('is_main'))
        duplicates.unlink()
        vals = {}
        if '; '.join(notes) != (self.note or ''):
            vals['note'] = '; '.join(notes)
        if was_main and not self.is_main and not self._other_main():
            vals['is_main'] = True
        if vals:
            self.write(vals)

    @api.model
    def _ensure_client(self, rows, partner, vals):
        """確保 rows（同一來源的關係人）有 partner，沒有就以委任人角色加入並設為主要聯絡人。

        沒有建立委任人角色（code = client）時不做。
        """
        if not partner or partner in rows.partner_id:
            return
        role = self.env['project.party.role'].sudo().search([('code', '=', 'client')], limit=1)
        if not role:
            return
        # 使用者指定的主要聯絡人若不是委任人（例如仲介），不要搶走
        main = rows.filtered('is_main')
        # sudo：這是系統自動補的列，能改客戶的人不一定有關係人的新增權限
        self.sudo().create({
            **vals, 'partner_id': partner.id, 'role_id': role.id,
            'is_main': not main or main.role_id == role})

    def action_open_source(self):
        """從關係人清單開啟所屬專案。"""
        self.ensure_one()
        return self.project_id._get_open_project_action()


class ProjectProject(models.Model):
    _inherit = 'project.project'

    project_ref = fields.Char(string='Project Number', copy=False, index=True, tracking=True)
    project_type_id = fields.Many2one(
        'dobtor.project.type', string='Project Type', ondelete='restrict', index=True, tracking=True)
    # 依分類分組、統計用；分類改名時跟著更新
    project_type_category_id = fields.Many2one(
        related='project_type_id.category_id', string='Project Category', store=True, index=True)
    assistant_id = fields.Many2one('res.users', string='Assistant', domain=[('share', '=', False)])
    party_ids = fields.One2many('project.party', 'project_id', string='Related Parties')
    show_party_fields = fields.Boolean(compute='_compute_show_party_fields')

    _sql_constraints = [
        ('project_ref_company_uniq', 'unique(project_ref, company_id)',
         'This project number is already used by another project.'),
    ]

    @api.depends('project_ref', 'project_type_id', 'assistant_id', 'party_ids')
    def _compute_show_party_fields(self):
        """沒有建立專案類型、也沒填過這些欄位時，專案表單維持原樣。"""
        has_type = self.env['dobtor.project.type']._is_in_use()
        for project in self:
            project.show_party_fields = has_type or bool(
                project.project_ref or project.project_type_id or project.assistant_id or project.party_ids)

    @api.depends('project_ref')
    def _compute_display_name(self):
        super()._compute_display_name()
        for project in self:
            if project.project_ref:
                project.display_name = f'{project.project_ref} {project.display_name or ""}'.strip()

    @api.model
    def _search_display_name(self, operator, value):
        """編號也能搜尋。不用 _rec_names_search：那會連空值一起比對編號，
        讓「名稱是空的」找出所有沒有編號的專案。"""
        domain = super()._search_display_name(operator, value)
        refs = [ref for ref in value if isinstance(ref, str) and ref] if isinstance(value, (list, tuple, set)) else value
        if refs and isinstance(refs, (str, list)):
            combine = expression.AND if operator in expression.NEGATIVE_TERM_OPERATORS else expression.OR
            domain = combine([domain, [('project_ref', operator, refs)]])
        # 顯示名稱是「編號 名稱」，整串貼上或匯入時也要找得到
        if (isinstance(value, str) and ' ' in value.strip()
                and operator not in expression.NEGATIVE_TERM_OPERATORS):
            ref, name = value.strip().split(' ', 1)
            domain = expression.OR([domain, [('project_ref', operator, ref), ('name', operator, name.strip())]])
        return domain

    @api.constrains('project_ref', 'company_id')
    def _check_project_ref(self):
        # SQL 唯一限制不管空值；沒有公司的專案各公司都看得到，所以和任何公司的同號都算重複
        for project in self.filtered('project_ref'):
            domain = [('project_ref', '=', project.project_ref), ('id', '!=', project.id)]
            if project.company_id:
                domain.append(('company_id', 'in', [project.company_id.id, False]))
            if self.sudo().with_context(active_test=False).search_count(domain, limit=1):
                raise ValidationError(_(
                    "Project number %(ref)s is already used by another project.", ref=project.project_ref))

    @api.model
    def _clean_project_ref(self, vals):
        if 'project_ref' in vals:
            vals = dict(vals, project_ref=(vals['project_ref'] or '').strip() or False)
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        projects = super().create([self._clean_project_ref(vals) for vals in vals_list])
        projects._ensure_client_party()
        return projects

    def write(self, vals):
        res = super().write(self._clean_project_ref(vals))
        if vals.get('partner_id') or vals.get('project_type_id'):
            self._ensure_client_party()
        return res

    def _ensure_client_party(self):
        """選定主要委託人後，確保關係人有這個人。

        只處理已使用關係人功能的專案，一般專案的資料不變；沒有建立委任人角色時也不做。
        """
        for project in self.sudo():
            if project.partner_id and (project.project_type_id or project.party_ids):
                self.env['project.party']._ensure_client(
                    project.party_ids, project.partner_id, {'project_id': project.id})

    def _get_open_project_action(self):
        """開啟專案表單。要改用其他表單的模組覆寫這裡。"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Project'),
            'res_model': 'project.project',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }
