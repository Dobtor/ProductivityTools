# -*- coding: utf-8 -*-
"""舊內網案件畫面有、新系統原本沒有的欄位（差異分析第 1、2 階段）。

- 卷號、當事人編號用 Odoo 原生序號（ir.sequence）。卷號每月從 001 起算：原生只會自動建「每年」的區間，
  所以預先建好每個月的子序號，排程維持 24 個月；管理者改成別的區間方式後，排程就不再動它。
- 酬金、收款、零用金一律用原生報價單、發票、付款、分析帳戶（見 land_accounting.py），這裡只把案件接上。
"""
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

CASE_SEQUENCE = 'dobtor_land.case_ref'
CLIENT_SEQUENCE = 'dobtor_land.client_ref'
MONTHS_AHEAD = 24
CLOSED_STAGES = ('case_stage_closed', 'case_stage_archived')
MODULE = 'dobtor_land_administration_agent'


class IrSequence(models.Model):
    _inherit = 'ir.sequence'

    def _land_is_monthly(self):
        """還是每月一個區間的才由我們補；管理者改成每年或不分區間就尊重他的設定。"""
        self.ensure_one()
        if not self.use_date_range:
            return False
        ranges = self.date_range_ids
        return not ranges or all((r.date_to - r.date_from).days <= 31 for r in ranges)

    def _land_ensure_months(self, start, months=MONTHS_AHEAD):
        """從 start 那個月起補齊 months 個月的子序號（已有的不動）。"""
        Range = self.env['ir.sequence.date_range'].sudo()
        for sequence in self.sudo().filtered(lambda s: s._land_is_monthly()):
            first = date(start.year, start.month, 1)
            existing = {(r.date_from.year, r.date_from.month) for r in sequence.date_range_ids}
            for offset in range(months):
                month = first + relativedelta(months=offset)
                if (month.year, month.month) not in existing:
                    Range.create({
                        'sequence_id': sequence.id, 'date_from': month,
                        'date_to': month + relativedelta(months=1, days=-1), 'number_next_actual': 1})

    @api.model
    def _land_cron_extend(self):
        sequence = self.env.ref('%s.sequence_case_ref' % MODULE, raise_if_not_found=False)
        if sequence:
            sequence._land_ensure_months(fields.Date.context_today(self))


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _land_assign_client_ref(self):
        """當事人編號＝原生「參考」欄。已有編號（例如從舊系統匯入）的不動。"""
        for partner in self.filtered(lambda p: not p.ref):
            partner.sudo().ref = self.env['ir.sequence'].sudo().next_by_code(CLIENT_SEQUENCE)


class ProjectProject(models.Model):
    _inherit = 'project.project'

    date_engaged = fields.Date(string='Engagement Date', default=fields.Date.context_today, tracking=True, copy=False)
    date_terminated = fields.Date(string='Termination Date', tracking=True, copy=False,
                                  help='The client ended the engagement. Explain why under Result.')
    land_date_closed = fields.Date(string='Closing Date', readonly=True, copy=False,
                                   help='Filled in when the case moves to Closed or Archived.')
    land_closed_user_id = fields.Many2one('res.users', string='Closed By', readonly=True, copy=False)
    archive_ref = fields.Char(string='Archive No.', copy=False, tracking=True)
    folder_count = fields.Integer(string='Folders', default=1, help='Number of paper folders, used when archiving.')
    intake_user_id = fields.Many2one('res.users', string='Intake By', domain=[('share', '=', False)],
                                     default=lambda self: self.env.user, tracking=True,
                                     help='Who took the engagement. Comes from the consultation when there is one.')
    related_case_ids = fields.Many2many(
        'project.project', 'land_case_related_rel', 'case_id', 'related_id', string='Related Cases',
        domain="[('id', '!=', id), ('is_internal_project', '=', False)]")
    mandate = fields.Text(string='Mandate', help='What the client asked us to do, item by item.')
    case_result = fields.Text(string='Result', help='Outcome and advice, filled in when closing or terminating.')
    property_ids = fields.One2many('land.case.property', 'project_id', string='Properties')
    correspondence_ids = fields.One2many('land.case.correspondence', 'project_id', string='Correspondence')
    handover_ids = fields.One2many('land.case.handover', 'project_id', string='Handovers')
    land_currency_id = fields.Many2one(related='company_id.currency_id', string='Land Currency')
    land_sale_order_count = fields.Integer(string='Quotations', compute='_compute_land_money')
    land_invoice_count = fields.Integer(string='Invoices', compute='_compute_land_money')
    land_unpaid_amount = fields.Monetary(string='Unpaid Fees', compute='_compute_land_money',
                                         currency_field='land_currency_id')
    land_petty_cash_balance = fields.Monetary(
        string='Petty Cash Balance', compute='_compute_land_money', currency_field='land_currency_id',
        help='Prepaid by the client minus fees paid on their behalf. Negative means the office has advanced money.')
    land_document_count = fields.Integer(string='Documents', compute='_compute_land_document_count')

    # ------------------------------------------------------------------ 編號
    @api.model
    def _land_next_case_ref(self, engaged=None):
        sequence = self.env.ref('%s.sequence_case_ref' % MODULE, raise_if_not_found=False)
        if not sequence:
            return False
        day = fields.Date.to_date(engaged) or fields.Date.context_today(self)
        sequence._land_ensure_months(day, months=1)
        # 同月已有手動輸入或匯入的舊卷號時跳過，不撞號
        Project = self.sudo().with_context(active_test=False)
        for _attempt in range(1000):
            ref = sequence.sudo().with_context(ir_sequence_date=day).next_by_id()
            if not Project.search_count([('project_ref', '=', ref)]):
                return ref
        return ref

    @api.model_create_multi
    def create(self, vals_list):
        # 有案由的才是案件；卷號空白時存檔取號，手動填的舊卷號照用
        for vals in vals_list:
            if vals.get('project_type_id') and not vals.get('project_ref'):
                vals['project_ref'] = self._land_next_case_ref(vals.get('date_engaged'))
        projects = super().create(vals_list)
        projects.partner_id._land_assign_client_ref()
        projects._land_name_analytic_accounts()
        for project in projects.filtered('related_case_ids'):
            project._land_mirror_related(project.related_case_ids, self.browse())
        return projects

    def write(self, vals):
        before = {project.id: project.related_case_ids for project in self} if 'related_case_ids' in vals else {}
        old_names = {project.id: project._land_analytic_names() for project in self} \
            if ('project_ref' in vals or 'name' in vals) else {}
        res = super().write(vals)
        if vals.get('project_type_id'):
            for project in self.filtered(lambda p: not p.project_ref):
                project.project_ref = self._land_next_case_ref(project.date_engaged)
        if vals.get('partner_id'):
            self.partner_id._land_assign_client_ref()
        if 'stage_id' in vals:
            self._land_track_closing()
        if old_names:
            for project in self:
                project._land_name_analytic_accounts(old_names[project.id])
        for project in self.filtered(lambda p: p.id in before):
            project._land_mirror_related(project.related_case_ids - before[project.id],
                                         before[project.id] - project.related_case_ids)
        return res

    def _land_mirror_related(self, added, removed):
        """相關案件兩邊都看得到。"""
        self.ensure_one()
        for case in added.filtered(lambda c: self not in c.related_case_ids):
            case.sudo().with_context(land_no_mirror=True).related_case_ids = [(4, self.id)]
        for case in removed.filtered(lambda c: self in c.related_case_ids):
            case.sudo().with_context(land_no_mirror=True).related_case_ids = [(3, self.id)]

    def _land_closed_stages(self):
        stages = self.env['project.project.stage']
        for name in CLOSED_STAGES:
            stages |= self.env.ref('%s.%s' % (MODULE, name), raise_if_not_found=False) or stages
        return stages

    def _land_track_closing(self):
        """進「結案」「歸檔」記下日期與結案人；回到辦理中就清掉（舊系統以 0 表示未結案）。"""
        closed = self._land_closed_stages()
        for project in self:
            if project.stage_id in closed and not project.land_date_closed:
                project.sudo().write({'land_date_closed': fields.Date.context_today(project),
                                      'land_closed_user_id': self.env.user.id})
            elif project.stage_id not in closed and project.land_date_closed:
                project.sudo().write({'land_date_closed': False, 'land_closed_user_id': False})

    # ------------------------------------------------------------------ 分析帳戶
    def _land_analytic_names(self):
        """系統給過的分析帳戶名稱：原生的「案件名」與我們的「卷號 案件名」。"""
        self.ensure_one()
        return {self.name, '%s %s' % (self.project_ref, self.name) if self.project_ref else self.name}

    def _land_name_analytic_accounts(self, previous=None):
        """分析帳戶名稱＝卷號＋案件名，找帳時一眼看出是哪一案。
        只改還是系統給的名稱（案件名或舊的「卷號 案件名」），會計自己改過的不動；
        但改案件名稱時原生一律把帳戶改成新案件名，這時照樣補上卷號。"""
        for project in self.filtered(lambda p: p.account_id and p.project_ref):
            name = '%s %s' % (project.project_ref, project.name)
            known = (previous or set()) | project._land_analytic_names()  # 原生改案件名時會先把帳戶改成案件名
            if project.account_id.name != name and project.account_id.name in known:
                # 名稱是可翻譯欄位：每個已安裝語言都寫，否則中文畫面仍是舊名
                for lang, _label in self.env['res.lang'].get_installed():
                    project.account_id.sudo().with_context(lang=lang).name = name

    def _land_ensure_analytic_account(self):
        """原生只在報價單「新建」專案時建分析帳戶；案件先成立的，在報價單確認時補上。"""
        missing = self.filtered(lambda p: not p.account_id)
        if missing:
            missing.sudo()._create_analytic_account()
        self._land_name_analytic_accounts()
        return self.account_id

    # ------------------------------------------------------------------ 案件上的數字
    def _land_sale_orders(self):
        self.ensure_one()
        SaleOrder = self.env['sale.order'].sudo()
        domain = [('opportunity_id.project_id', '=', self.id)]
        if 'project_id' in SaleOrder._fields:
            domain = ['|', ('project_id', '=', self.id)] + domain
        return SaleOrder.search(domain)

    def _land_invoices(self):
        self.ensure_one()
        return self._land_sale_orders().invoice_ids.filtered(lambda m: m.state == 'posted')

    @api.depends('account_id')
    def _compute_land_money(self):
        petty_accounts = self.env['account.account']._land_petty_cash_accounts()
        for project in self:
            if not project.id:
                project.update({'land_sale_order_count': 0, 'land_invoice_count': 0,
                                'land_unpaid_amount': 0, 'land_petty_cash_balance': 0})
                continue
            invoices = project._land_invoices()
            balance = 0
            if project.account_id and petty_accounts:
                lines = self.env['account.analytic.line'].sudo().search([
                    ('account_id', '=', project.account_id.id), ('general_account_id', 'in', petty_accounts.ids)])
                balance = sum(lines.mapped('amount'))
            project.update({
                'land_sale_order_count': len(project._land_sale_orders()),
                'land_invoice_count': len(invoices),
                'land_unpaid_amount': sum(invoices.mapped('amount_residual_signed')),
                'land_petty_cash_balance': balance,
            })

    def _compute_land_document_count(self):
        counts = dict(self.env['ir.attachment']._read_group(
            [('res_model', '=', 'project.project'), ('res_id', 'in', self.ids)], ['res_id'], ['__count']))
        for project in self:
            project.land_document_count = counts.get(project.id, 0)

    # ------------------------------------------------------------------ 按鈕
    def action_land_quotations(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('sale.action_quotations_with_onboarding')
        action.update({'domain': [('id', 'in', self._land_sale_orders().ids)], 'context': {'create': False}})
        return action

    def action_land_invoices(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('account.action_move_out_invoice_type')
        action.update({'domain': [('id', 'in', self._land_invoices().ids)], 'context': {'create': False}})
        return action

    def action_land_petty_cash(self):
        self.ensure_one()
        accounts = self.env['account.account']._land_petty_cash_accounts()
        return {
            'type': 'ir.actions.act_window', 'name': _('Petty Cash'), 'res_model': 'account.analytic.line',
            'view_mode': 'list,form',
            # 指定原生分析明細畫面：裝了工時模組時，預設清單是工時（只顯示時數、看不到金額）
            'views': [(self.env.ref('analytic.view_account_analytic_line_tree').id, 'list'),
                      (self.env.ref('analytic.view_account_analytic_line_form').id, 'form')],
            'search_view_id': [self.env.ref('analytic.view_account_analytic_line_filter').id],
            'domain': [('account_id', '=', self.account_id.id), ('general_account_id', 'in', accounts.ids)],
            'context': {'create': False},
        }

    def action_land_documents(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Documents'), 'res_model': 'ir.attachment',
            'view_mode': 'list,form',
            'views': [(self.env.ref('%s.land_document_view_list' % MODULE).id, 'list'),
                      (self.env.ref('%s.land_document_view_form' % MODULE).id, 'form')],
            'search_view_id': [self.env.ref('%s.land_document_view_search' % MODULE).id],
            'domain': [('res_model', '=', 'project.project'), ('res_id', '=', self.id)],
            'context': {'default_res_model': 'project.project', 'default_res_id': self.id,
                        'search_default_group_category': 1},
        }

    def action_land_handover(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Hand Over'), 'res_model': 'land.case.handover.wizard',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_project_id': self.id, 'default_to_assistant_id': self.assistant_id.id},
        }

    # ------------------------------------------------------------------ 報表（案件 › 報表）
    @api.model
    def _land_action_petty_cash_by_client(self):
        accounts = self.env['account.account']._land_petty_cash_accounts()
        return {
            'type': 'ir.actions.act_window', 'name': _('Petty Cash by Client'), 'res_model': 'account.move.line',
            'view_mode': 'list',
            'views': [(self.env.ref('account.view_move_line_tree').id, 'list')],
            'domain': [('account_id', 'in', accounts.ids), ('parent_state', '=', 'posted')],
            'context': {'group_by': ['partner_id'], 'create': False},
        }

    @api.model
    def _land_action_unpaid_fees(self):
        action = self.env['ir.actions.actions']._for_xml_id('account.action_move_out_invoice_type')
        action.update({
            'name': _('Unpaid Fees'),
            'display_name': _('Unpaid Fees'),  # 網頁用 display_name 當標題，只改 name 會顯示「發票」
            'domain': [('move_type', '=', 'out_invoice'), ('state', '=', 'posted'),
                       ('payment_state', 'in', ('not_paid', 'partial'))],
            'context': {'group_by': ['partner_id'], 'create': False},
        })
        return action


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _land_case(self):
        self.ensure_one()
        case = self.project_id if 'project_id' in self._fields else self.env['project.project']
        return case or self.opportunity_id.project_id

    def action_confirm(self):
        """酬金報價確認：案件沒有分析帳戶就建，明細沒指定分析帳戶的帶上案件的，開發票時原生會一起帶過去。"""
        for order in self:
            case = order._land_case()
            if not case or case.is_internal_project:
                continue
            account = case._land_ensure_analytic_account()
            for line in order.order_line.filtered(lambda l: not l.display_type and not l.analytic_distribution):
                line.analytic_distribution = {str(account.id): 100}
        return super().action_confirm()


class LandCaseProperty(models.Model):
    """標的：舊系統寫在「委辦權限」文字裡的段、地號、建號、面積、權利範圍。"""
    _name = 'land.case.property'
    _description = 'Case Property'
    _order = 'project_id, sequence, id'

    project_id = fields.Many2one('project.project', string='Case', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection([('land', 'Land'), ('building', 'Building')], string='Kind', required=True, default='land')
    city = fields.Char(string='City')
    district = fields.Char(string='District')
    section = fields.Char(string='Section')
    subsection = fields.Char(string='Subsection')
    number = fields.Char(string='Lot / Building No.', required=True)
    area = fields.Float(string='Area (m²)', digits=(16, 2))
    share = fields.Char(string='Share', help='Right scope, for example 1/4.')
    owner_party_id = fields.Many2one('project.party', string='Owner', domain="[('project_id', '=', project_id)]")
    note = fields.Char(string='Remarks')

    @api.depends('kind', 'city', 'district', 'section', 'subsection', 'number')
    def _compute_display_name(self):
        labels = dict(self._fields['kind']._description_selection(self.env))
        for prop in self:
            place = ''.join(filter(None, (prop.city, prop.district, prop.section and prop.section + _('Section'),
                                          prop.subsection and prop.subsection + _('Subsection'))))
            prop.display_name = '%s %s %s' % (place, prop.number or '', labels.get(prop.kind, '')) if place \
                else '%s %s' % (prop.number or '', labels.get(prop.kind, ''))


class LandCorrespondenceType(models.Model):
    _name = 'land.correspondence.type'
    _description = 'Correspondence Type'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class LandCaseCorrespondence(models.Model):
    """收發文：送件收件號、補正、駁回、登記完畢、稅單。附檔掛在案件上，權限跟著案件。"""
    _name = 'land.case.correspondence'
    _description = 'Case Correspondence'
    _order = 'date desc, id desc'

    project_id = fields.Many2one('project.project', string='Case', required=True, ondelete='cascade', index=True)
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    direction = fields.Selection([('in', 'Received'), ('out', 'Sent')], string='Direction', required=True, default='in')
    type_id = fields.Many2one('land.correspondence.type', string='Type', required=True)
    agency = fields.Char(string='Authority')
    reference = fields.Char(string='Reference No.', help='For example the land office receipt number.')
    summary = fields.Char(string='Summary')
    user_id = fields.Many2one('res.users', string='Handled By', default=lambda self: self.env.user)
    attachment_ids = fields.Many2many('ir.attachment', 'land_correspondence_attachment_rel', 'correspondence_id',
                                      'attachment_id', string='Files')

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._land_attach_to_case()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'attachment_ids' in vals or 'project_id' in vals:
            self._land_attach_to_case()
        return res

    def _land_attach_to_case(self):
        for record in self:
            record.attachment_ids.sudo().filtered(
                lambda a: (a.res_model, a.res_id) != ('project.project', record.project_id.id)
            ).write({'res_model': 'project.project', 'res_id': record.project_id.id})


class LandCaseHandover(models.Model):
    _name = 'land.case.handover'
    _description = 'Case Handover'
    _order = 'date desc, id desc'

    project_id = fields.Many2one('project.project', string='Case', required=True, ondelete='cascade', index=True)
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    from_user_id = fields.Many2one('res.users', string='From')
    to_user_id = fields.Many2one('res.users', string='To')
    from_assistant_id = fields.Many2one('res.users', string='Assistant Before')
    to_assistant_id = fields.Many2one('res.users', string='Assistant After')
    todo_count = fields.Integer(string='To-dos Moved')
    note = fields.Char(string='Remarks')


class LandCaseHandoverWizard(models.TransientModel):
    _name = 'land.case.handover.wizard'
    _description = 'Hand Over a Case'

    project_id = fields.Many2one('project.project', string='Case', required=True)
    to_user_id = fields.Many2one('res.users', string='New Land Agent in Charge', required=True,
                                 domain=[('share', '=', False)])
    to_assistant_id = fields.Many2one('res.users', string='New Assistant', domain=[('share', '=', False)])
    move_todos = fields.Boolean(string='Move Open To-dos', default=True,
                                help="The previous people's open to-dos on this case and its steps go to the new people.")
    note = fields.Char(string='Remarks')

    def action_hand_over(self):
        self.ensure_one()
        case = self.project_id
        old_user, old_assistant = case.user_id, case.assistant_id
        moved = 0
        if self.move_todos:
            steps = case.with_context(active_test=False).task_ids
            activities = self.env['mail.activity'].sudo().search([
                '|', '&', ('res_model', '=', 'project.project'), ('res_id', '=', case.id),
                '&', ('res_model', '=', 'project.task'), ('res_id', 'in', steps.ids)])
            for old, new in ((old_user, self.to_user_id), (old_assistant, self.to_assistant_id)):
                if old and new and old != new:
                    todos = activities.filtered(lambda a: a.user_id == old)
                    todos.write({'user_id': new.id})
                    moved += len(todos)
        case.write({'user_id': self.to_user_id.id, 'assistant_id': self.to_assistant_id.id})
        self.env['land.case.handover'].create({
            'project_id': case.id, 'from_user_id': old_user.id, 'to_user_id': self.to_user_id.id,
            'from_assistant_id': old_assistant.id, 'to_assistant_id': self.to_assistant_id.id,
            'todo_count': moved, 'note': self.note})
        return {'type': 'ir.actions.act_window_close'}


class LandDocumentCategory(models.Model):
    _name = 'land.document.category'
    _description = 'Document Category'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class IrAttachment(models.Model):
    _inherit = 'ir.attachment'

    land_category_id = fields.Many2one('land.document.category', string='Document Category', index='btree_not_null')
