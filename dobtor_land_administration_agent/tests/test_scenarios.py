# -*- coding: utf-8 -*-
"""規格 10 的九個驗收情境，一個情境一個測試。除主管情境外都用承辦帳號。"""
from datetime import date, timedelta

from lxml import etree

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form
from odoo.tests.common import freeze_time, tagged
from odoo.tools.safe_eval import safe_eval

from .test_flow import HOLIDAYS, START, L, LandFlow


@tagged('post_install', '-at_install')
@freeze_time('2026-12-21 02:00:00')
class TestScenarios(LandFlow):

    def _cases_of(self, partner, user=None):
        """聯絡人 › 相關案件，以使用者本人的權限。"""
        partner = partner.with_user(user or self.assistant)
        rows = self.env['project.party'].with_user(user or self.assistant).search(
            partner.action_view_related_projects()['domain'])
        self.assertEqual(partner.party_count, len(rows))
        return rows

    def test_1_sale(self):
        """買賣：一位買方、兩位賣方、仲介。"""
        people = {name: self._partner(name) for name in ('Buyer', 'Seller one', 'Seller two', 'Broker')}
        roles = {'Buyer': '買方', 'Seller one': '賣方', 'Seller two': '賣方', 'Broker': '仲介'}
        case = self._case('House sale', partner=people['Buyer'])
        case.write({'party_ids': [Command.create({'partner_id': partner.id, 'role_id': self._role(roles[name]).id})
                                  for name, partner in people.items()]})
        for name, partner in people.items():
            rows = self._cases_of(partner)
            self.assertEqual(rows.project_id, case, name)
            self.assertIn(self._role(roles[name]), rows.role_id)

        steps = self._apply(case)
        self.assertEqual(len(steps), 7)
        self.assertEqual(len(case.milestone_ids), 4, '四期款，同名合併')
        # 逐步核對工作天數：只看完成日不落在假日不夠，中間的假日沒跳過也要抓得到
        previous = START - timedelta(days=1)
        for step in steps:
            end = fields.Date.context_today(step, step._step_due())
            span = [previous + timedelta(days=i) for i in range(1, (end - previous).days + 1)]
            workdays = [day for day in span if day.weekday() < 5 and day not in HOLIDAYS]
            self.assertEqual(workdays[-1:], [end], '%s 完成日要是工作日' % step.name)
            self.assertEqual(len(workdays), step.activity_plan_id.duration_days, step.name)
            if 'date_start' in step._fields:
                self.assertEqual(fields.Date.context_today(step, step.date_start), workdays[0], step.name)
            previous = end
        self.assertGreater(previous, HOLIDAYS[1], '前提：期間真的跨過假日')

    def test_2_inheritance(self):
        """繼承：多位繼承人，其中一人另有買賣案。"""
        heirs = [self._partner('Heir %s' % i) for i in range(3)]
        heir_role, buyer = self._role('繼承人'), self._role('買方')
        inheritance = self._case('Inheritance', partner=heirs[0], case_type=self.inheritance)
        inheritance.write({'party_ids': [
            Command.create({'partner_id': heir.id, 'role_id': heir_role.id}) for heir in heirs]})
        sale = self._case('Sale', partner=self._partner('Someone'))
        sale.write({'party_ids': [Command.create({'partner_id': heirs[1].id, 'role_id': buyer.id})]})
        rows = self._cases_of(heirs[1])
        self.assertEqual({(row.project_id, row.role_id) for row in rows}, {(inheritance, heir_role), (sale, buyer)})
        self.assertEqual(self._cases_of(heirs[2]).project_id, inheritance)

    def test_3_consultation_to_case(self):
        """諮詢登錄三位關係人，立案後不用重打；兩邊各改一筆，另一邊相同。"""
        lead = self._consult('Gift of land', self._partner('Donor'))
        with Form(lead, view=L + 'consult_view_form') as form:
            for name, role in (('Donee', '受贈人'), ('Opposite', '相對人')):
                with form.party_ids.new() as line:
                    line.contact_name = name
                    line.role_id = self._role(role)
        before = lead.party_ids
        self.assertEqual(len(before), 3, '委任人自動帶入，再加兩位')
        total = self.env['project.party'].search_count([])
        case = self._engage(lead)
        self.assertEqual(case.party_ids, before, '同一筆資料')
        self.assertEqual(self.env['project.party'].search_count([]), total)
        donee, opposite = (before.filtered(lambda p, n=name: p.contact_name == n) for name in ('Donee', 'Opposite'))
        lead.write({'project_party_ids': [Command.update(donee.id, {'note': 'from consultation'})]})
        case.write({'party_ids': [Command.update(opposite.id, {'note': 'from case'})]})
        self.env.invalidate_all()
        notes = {'Donee': 'from consultation', 'Opposite': 'from case', False: False}
        for rows in (lead.project_party_ids, case.party_ids):
            self.assertEqual({row.contact_name: row.note for row in rows}, notes)

    def test_4_not_engaged(self):
        """沒有委任：用相對人姓名仍可查到該次諮詢。"""
        lead = self._consult('Boundary survey', self._partner('Asker'))
        lead.write({'party_ids': [Command.create(
            {'contact_name': 'Neighbour Wang', 'role_id': self._role('相對人').id})]})
        self.env['crm.lead.lost'].with_user(self.assistant).create({'lead_ids': [Command.set(lead.ids)]}) \
            .action_lost_reason_apply()
        self.assertFalse(lead.active)
        Party = self.env['project.party'].with_user(self.assistant).with_context(land_ui=True)
        row = Party.search([('display_name', 'ilike', 'Neighbour')])
        self.assertEqual(row.lead_id, lead)
        self.assertEqual(row.stage_label, 'Not engaged')
        action = row.action_open_source()
        self.assertEqual((action['res_model'], action['res_id']), ('crm.lead', lead.id))
        self.assertFalse(Party.search([('display_name', 'ilike', 'Neighbour Lee')]))

    def _conversation(self, client, cases, **vals):
        return self.env['discuss.channel'].with_user(self.assistant).create({
            'name': 'Client talk', 'channel_type': 'group',
            'channel_member_ids': [Command.create({'partner_id': client.id})],
            'project_ids': [Command.set(cases.ids)], **vals})

    def _check_message_to_todo(self, channel, client, first, second):
        steps = self._apply(second)
        message = channel.sudo().message_post(
            body='Documents on Tuesday afternoon', message_type='comment',
            author_id=client.id).with_user(self.assistant)
        form = self._open(message.action_create_activity_from_message())
        self.assertEqual(form.project_id, first, '預設第一個連結的案件')
        form.project_id = second
        self.assertEqual(form.task_id, steps[0], '步驟跟著換成該案件的')
        form.task_id = steps[1]
        form.summary = 'Receive documents'
        todo = self._delegate(form)
        self.assertEqual((todo.res_model, todo.res_id), ('project.task', steps[1].id))
        self.assertEqual(todo.project_id, second)
        self.assertEqual(todo.source_message_id, message)
        self.assertFalse(self.env['mail.activity'].search_count([('project_id', '=', first.id)]), '沒有掛到另一案')

    def test_5_documents_by_message(self):
        """同一客戶兩案，對話轉待辦時選定其中一案與步驟。"""
        client = self._partner('Two cases')
        first, second = self._case('First', partner=client), self._case('Second', partner=client)
        self._check_message_to_todo(self._conversation(client, first | second), client, first, second)

    def test_5_documents_by_line(self):
        """同上，真的 LINE 頻道（有安裝時）。關閉同步，不會對外連線。"""
        if 'line_source_id' not in self.env['discuss.channel']._fields:
            self.skipTest('dobtor_line_message is not installed')
        client = self._partner('Two LINE cases')
        first, second = self._case('First', partner=client), self._case('Second', partner=client)
        channel = self._conversation(
            client, first | second, line_source_type='user', line_source_id='U-test', line_sync_enabled=False)
        self.assertTrue(channel.is_line_channel)
        self._check_message_to_todo(channel, client, first, second)

    def test_6_manager_overview(self):
        """主管：清單看得出下一步、誰做、到期、在等誰；需要處理只列該處理的。"""
        case, waiting, unassigned, closed = (self._case(name) for name in ('Normal', 'Waiting', 'Unassigned', 'Closed'))
        for record in (case, waiting, unassigned, closed):
            self._apply(record)
        waiting._current_step().stage_id = waiting.type_ids.filtered(lambda s: s.step_state == 'wait_third')
        unassigned.user_id = False
        closed.stage_id = self.env.ref(L + 'case_stage_closed')
        # 到期日移遠：沒有逾期、也不在提前天數內，就不該列出
        for record in (case, waiting):
            self._todos(record._current_step()).write({'date_deadline': date(2027, 3, 1)})
            record._step_tasks().write({record.env['project.task']._step_due_field(): '2027-03-10 09:00:00'})
        self.env.flush_all()
        self.env.invalidate_all()

        Case = self.env['project.project'].with_user(self.boss)
        ours = [('id', 'in', (case | waiting | unassigned | closed).ids)]
        names = ['next_summary', 'next_user_id', 'next_date', 'waiting_for', 'attention']
        rows = {row['id']: row for row in Case.search_read(ours, names)}
        todo = self._todos(case._current_step()).sorted(lambda a: (a.date_deadline, a.id))[0]
        row = rows[case.id]
        self.assertEqual((row['next_summary'], row['next_user_id'][0], row['next_date'], row['waiting_for']),
                         (todo.summary, todo.user_id.id, todo.date_deadline, 'internal'))
        self.assertEqual(rows[waiting.id]['waiting_for'], 'third_party')
        self.assertFalse(rows[closed.id]['waiting_for'])
        self.assertEqual(Case.search(ours + [('attention', '!=', False)]), unassigned.with_user(self.boss))
        self.assertEqual(rows[unassigned.id]['attention'], 'unassigned')
        # 隔天以後沒有人動過，靠每日更新變成逾期
        with freeze_time('2027-03-02 02:00:00'):
            Case.sudo()._cron_refresh_progress()
            self.env.invalidate_all()
            self.assertEqual(Case.search(ours + [('attention', '=', 'overdue')]),
                             (case | waiting | unassigned).with_user(self.boss))

    def _open_list(self, name, ours):
        """和網頁一樣開清單：動作的條件加上預設篩選與分組，讀清單上的欄位。

        回傳 {分組標題: [列]}；列的選項欄位換成畫面上的文字。"""
        Case = self.env['project.project'].with_user(self.boss).with_context(lang='en_US')
        action = self.env['ir.actions.act_window'].with_user(self.boss)._for_xml_id(L + name)
        views = [(view_id, kind) for view_id, kind in action['views']] + [(action['search_view_id'][0], 'search')]
        result = Case.get_views(views)
        self.assertEqual(action['views'][0][1], 'list')
        rows_arch, search = (etree.fromstring(result['views'][kind]['arch']) for kind in ('list', 'search'))
        context = safe_eval(action['context'])
        domain, groupby = safe_eval(action['domain']) + ours, []
        for key in context:
            if key.startswith('search_default_'):
                node, = search.xpath("//filter[@name='%s']" % key.removeprefix('search_default_'))
                domain += safe_eval(node.get('domain') or '[]')
                groupby += [safe_eval(node.get('context') or '{}').get('group_by')]
        groupby, = filter(None, groupby)
        info = result['models']['project.project']['fields']
        spec = {node.get('name'): {'fields': {'display_name': {}}} if info[node.get('name')].get('relation') else {}
                for node in rows_arch.iter('field')}

        def shown(field, value):
            if isinstance(value, dict):
                return value['display_name']
            return dict(info[field].get('selection') or []).get(value, value)

        groups = {}
        for group in Case.with_context(**context).web_read_group(domain, [], [groupby])['groups']:
            value = group[groupby]
            title = value[1] if isinstance(value, tuple) else shown(groupby, value)
            records = Case.web_search_read(group['__domain'], spec)['records']
            if records:
                groups[str(title)] = [{name: shown(name, row[name]) for name in spec} for row in records]
        return groups

    def test_6_manager_screens(self):
        """主管打開的兩個清單：案件清單看得出進度，需要處理只列該處理的，依原因分組。"""
        normal, waiting, unassigned, closed = (
            self._case(name, project_ref='S6-%s' % name) for name in ('Normal', 'Waiting', 'Unassigned', 'Closed'))
        for case in (normal, waiting, unassigned, closed):
            self._apply(case)
            self._todos(case._current_step()).write({'date_deadline': date(2027, 3, 1)})
            case._step_tasks().write({case.env['project.task']._step_due_field(): '2027-03-10 09:00:00'})
        waiting._current_step().stage_id = waiting.type_ids.filtered(lambda s: s.step_state == 'wait_third')
        unassigned.user_id = False
        closed.stage_id = self.env.ref(L + 'case_stage_closed')
        self.env.flush_all()
        self.env.invalidate_all()
        ours = [('id', 'in', (normal | waiting | unassigned | closed).ids)]

        groups = self._open_list('case_action', ours)
        self.assertEqual(list(groups), [normal.sudo().stage_id.name], '依階段分組；預設不列結案')
        rows = {row['project_ref']: row for rows in groups.values() for row in rows}
        self.assertEqual(set(rows), {'S6-Normal', 'S6-Waiting', 'S6-Unassigned'})
        todo = normal.next_activity_id
        self.assertTrue(todo)
        row = rows['S6-Normal']
        self.assertEqual(
            {name: row[name] for name in ('next_summary', 'next_user_id', 'step_progress', 'waiting_for', 'user_id')},
            {'next_summary': todo.summary, 'next_user_id': todo.user_id.name, 'step_progress': '0 / 7',
             'waiting_for': 'Our Office', 'user_id': self.agent.name})
        self.assertEqual(fields.Date.to_date(row['next_date']), date(2027, 3, 1))
        self.assertEqual(rows['S6-Waiting']['waiting_for'], 'Authority')

        def attention():
            return {title: {row['project_ref'] for row in rows}
                    for title, rows in self._open_list('case_action_attention', ours).items()}

        self.assertEqual(attention(), {'Not Assigned': {'S6-Unassigned'}})
        with freeze_time('2027-02-27 02:00:00'):
            # 期間有動靜，才不會先算成停滯
            (normal | waiting)._progress_touch()
            self.env['project.project'].sudo()._cron_refresh_progress()
            self.env.invalidate_all()
            self.assertEqual(attention(), {
                'Not Assigned': {'S6-Unassigned'}, 'Due Soon': {'S6-Normal', 'S6-Waiting'}})
        with freeze_time('2027-03-02 02:00:00'):
            self.env['project.project'].sudo()._cron_refresh_progress()
            self.env.invalidate_all()
            self.assertEqual(attention(), {'Overdue': {'S6-Normal', 'S6-Waiting', 'S6-Unassigned'}},
                             '一個案件只列一個原因，逾期優先')

    def test_7_assistant_day(self):
        """助理日常：從每週待辦完成自己的待辦，按完成步驟，下一步自動開始。"""
        case = self._case()
        steps = self._apply(case)
        mine = self.env['mail.activity'].with_user(self.assistant).search(
            [('user_id', '=', self.assistant.id), ('project_id', '=', case.id)])
        self.assertTrue(mine)
        self.assertEqual(set(mine.mapped('res_id')), {steps[0].id})
        for todo in self._todos(steps[0]):
            self._complete(todo)
        steps[0].action_step_done()
        self.env.invalidate_all()
        self.assertEqual(self._states(steps)[:3], ['done', 'doing', 'todo'])
        self.assertEqual(case.next_activity_id, self._todos(steps[1]).sorted(lambda a: (a.date_deadline, a.id))[0])

    def test_8_confidential(self):
        """機密案件：未受邀者從案件、關係人、聯絡人、搜尋、匯出、待辦都看不到。"""
        client = self._partner('Hidden client')
        case = self._case('Hidden case', partner=client, project_ref='HIDDEN-8')
        steps = self._apply(case)
        todos = self._todos(steps[0])
        case.sudo().message_unsubscribe(case.sudo().message_partner_ids.ids)
        case.sudo().message_subscribe((self.assistant | self.agent).partner_id.ids)
        case.privacy_visibility = 'followers'
        self.outsider.groups_id = [Command.link(self.env.ref('base.group_allow_export').id)]
        for user, seen in ((self.assistant, True), (self.outsider, False)):
            self.env.flush_all()
            self.env.invalidate_all()
            env = self.env(user=user)
            self.assertEqual(bool(env['project.project'].search([('id', '=', case.id)])), seen)
            self.assertEqual(bool(env['project.project'].name_search('HIDDEN-8')), seen)
            self.assertEqual(bool(env['project.party'].search([('project_id', '=', case.id)])), seen)
            self.assertEqual(bool(self._cases_of(client, user)), seen)
            self.assertEqual(bool(env['mail.activity'].search([('id', 'in', todos.ids)])), seen)
        self.env.invalidate_all()
        for record in (case, case.party_ids, todos):
            with self.assertRaises(AccessError):
                record.with_user(self.outsider).export_data(['display_name'])

    def test_9_accounting_boundary(self):
        """諮詢與案件的選單沒有收款與發票；卷號唯一，可用來對照舊內網的案件。"""
        menus = self.env['ir.ui.menu'].with_user(self.assistant).load_web_menus(False)
        apps = {self.env.ref(xmlid).id for xmlid in ('crm.crm_menu_root', 'project.menu_main_pm')}
        models = {self.env['ir.actions.act_window'].browse(menu['actionID']).sudo().res_model for menu in menus.values()
                  if menu['appID'] in apps and menu['actionModel'] == 'ir.actions.act_window'}
        self.assertTrue(models)
        self.assertFalse([name for name in models if name.startswith(('account.', 'payment.'))])
        for name in ('account.move', 'account.payment'):
            if name in self.env:
                self.assertFalse(self.env[name].with_user(self.assistant).has_access('create'), name)
        case = self._case('Old intranet', project_ref='L202612011')
        found = self.env['project.project'].with_user(self.assistant).name_search('L202612011')
        self.assertEqual([row[0] for row in found], [case.id])
        with self.assertRaises(ValidationError):
            self._case('Same number', project_ref='L202612011', company_id=False)
