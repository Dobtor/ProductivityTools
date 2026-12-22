# -*- coding: utf-8 -*-
"""地政範本資料：與規格 09 的原文（spec_09.txt）逐項比對，並以承辦帳號實際套用。"""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from freezegun import freeze_time

from odoo import Command, fields
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import file_open, html2plaintext

MODULE = 'dobtor_land_administration_agent'
ROLES = ('委任人、買方、賣方、贈與人、受贈人、被繼承人、繼承人、權利人、義務人、債務人、共有人、委託人、受託人、受益人、'
         '申請人、仲介、協同代書、貸款銀行、履約保證銀行、代理人、相對人、介紹人').split('、')
HOLIDAYS = {date(2026, 12, 25), date(2027, 1, 1)}


def read_spec():
    """→ {'groups': {案由: 大類}, 'roles': {案由: [角色]}, 'cases': {範本的案由: {'steps'}}, 'tables': {對象: [名稱]},
    'services': {名稱: 金額}}。範本標題：「（通用）」＝不分案由，「（停用）」＝停用的案由。"""
    with file_open(MODULE + '/tests/spec_09.txt') as spec_file:
        lines = [line.strip() for line in spec_file]
    groups, roles, cases, tables, services = {}, {}, {}, {}, {}
    section = case = None
    for line in lines:
        cells = [cell.strip() for cell in line.split('|')]
        if line.startswith('## '):
            section, case = line[3:], None
        elif line.startswith('### '):
            case = cases.setdefault(line[4:], {'steps': []})
        elif case is not None and cells[0].isdigit():
            todos = []
            for text in cells[7].split('；'):
                name, detail = re.fullmatch(r'(.+)（(.+)）', text).groups()
                detail = detail.split('，')
                todos.append((name, detail[0], int(re.search(r'\d+', detail[1]).group()), '緊急' in detail))
            case['steps'].append({
                'name': cells[1], 'milestone': cells[2], 'role': cells[3], 'days': int(cells[5]),
                'docs': cells[6], 'todos': todos})
        elif section and section.startswith('案由') and len(cells) == 3 and cells[0] not in ('大類', '停用'):
            groups[cells[1]] = cells[0]
            roles[cells[1]] = cells[2].split('、')
        elif section and section.startswith('諮詢階段') and len(cells) == 2:
            tables[cells[0]] = cells[1].split('、')
        elif section and section.startswith('服務項目') and len(cells) == 4 and cells[1] != '元':
            services[cells[0]], services[cells[2]] = (int(cells[i].replace(',', '')) for i in (1, 3))
    return {'groups': groups, 'roles': roles, 'cases': cases, 'tables': tables, 'services': services}


def workday_add(day, count):
    """獨立於程式的工作日計算。"""
    while count or day.weekday() > 4 or day in HOLIDAYS:
        day += timedelta(days=1)
        if count and day.weekday() < 5 and day not in HOLIDAYS:
            count -= 1
    return day


def schedule(steps):
    """每一步的 (開始, 完成)：第一步 12/21，其餘為前一步完成後隔 1 個工作天。"""
    result, start = [], date(2026, 12, 21)
    for step in steps:
        end = workday_add(start, step['days'] - 1)
        result.append((start, end))
        start = workday_add(end, 1)
    return result


class LandData(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.spec = read_spec()
        cls.Template = cls.env['dobtor.project.template']

    def _ours(self, model):
        """本模組資料檔建立的紀錄。"""
        data = self.env['ir.model.data'].search([('module', '=', MODULE), ('model', '=', model)])
        return self.env[model].with_context(active_test=False).browse(data.mapped('res_id')).exists()

    def _template(self, case, default=True):
        """case 是 spec 的範本標題。"""
        type_domain = [('project_type_id', '=', False)] if case == '（通用）' else [
            ('project_type_id.name', '=', case.removesuffix('（停用）'))]
        return self.Template.with_context(active_test=False).search(type_domain + [
            ('is_default', '=', default), ('id', 'in', self._ours('dobtor.project.template').ids)])


@tagged('post_install', '-at_install')
class TestLandData(LandData):

    def test_spec_is_complete(self):
        """預期值本身要讀得完整，否則後面的比對會空轉。"""
        self.assertEqual(len(self.spec['groups']), 69)
        self.assertEqual(len(set(self.spec['groups'].values())), 15)
        self.assertEqual(len(self.spec['cases']), 19)
        self.assertEqual(len(self.spec['services']), 20)
        self.assertEqual(sum(len(case['steps']) for case in self.spec['cases'].values()), 90)
        self.assertEqual(len(self.spec['cases']['一般買賣']['steps']), 7)
        self.assertEqual(self.spec['cases']['一般買賣']['steps'][0]['todos'][0], ('核對雙方身分與權狀', '地政士', 0, True))

    def test_case_types_and_roles(self):
        types = self._ours('dobtor.project.type').sorted(lambda t: (t.group_name, t.sequence))
        self.assertEqual(types.filtered('active').mapped('name'), list(self.spec['groups']), '依代碼表的順序')
        self.assertEqual(sorted(types.filtered(lambda t: not t.active).mapped('name')), ['交換', '剩餘財產分配'])
        for case_type in types.filtered('active'):
            self.assertEqual(case_type.group_name, self.spec['groups'][case_type.name])
            self.assertEqual(set(case_type.role_ids.mapped('name')),
                             set(self.spec['roles'][case_type.name]), case_type.name)
        roles = self._ours('project.party.role').sorted('sequence')
        self.assertEqual(roles.mapped('name')[:len(ROLES)], ROLES)
        self.assertEqual(len(roles), len(set(roles.mapped('name'))))
        self.assertEqual(roles.filtered('code').mapped(lambda r: (r.name, r.code)), [('委任人', 'client')])

    def test_templates(self):
        self.assertEqual(len(self._ours('dobtor.project.template')), 20, '19 份加買賣無貸款')
        for case, expected in self.spec['cases'].items():
            template = self._template(case)
            self.assertEqual(len(template), 1, case)
            self.assertIn('待地政士確認', template.note)
            self._check_lines(template, expected['steps'], case)

    def test_sale_without_loan(self):
        steps = [dict(step) for step in self.spec['cases']['一般買賣']['steps']]
        steps[4].update(name='送件：所有權移轉', docs='完稅證明')
        template = self._template('一般買賣', default=False)
        self._check_lines(template, steps, '一般買賣')
        self.assertIn('登錄稅單、通知繳稅', template.line_ids.plan_id.mapped('name'), '沒有貸款仍要繳稅')
        plans = template.line_ids.plan_id
        text = ' '.join(plans.mapped('name') + plans.template_ids.mapped('summary')
                        + [html2plaintext(note) for note in plans.mapped('step_note')])
        self.assertNotRegex(text, '抵押|貸款')
        self.assertIn('抵押', ' '.join(self._template('一般買賣').line_ids.plan_id.mapped('name')))

    def _check_lines(self, template, steps, case):
        lines = template.line_ids.sorted('sequence')
        self.assertEqual(len(lines), len(steps), case)
        for index, (line, step) in enumerate(zip(lines, steps)):
            plan, label = line.plan_id, '%s / %s' % (case, step['name'])
            # 同名但人、天數或文件不同的步驟另立一份，名稱後面加案由
            # 同名但人、天數或文件不同的另立一份，名稱後面加上當時的案由
            self.assertRegex(plan.name, '^%s(（.+）)?$' % re.escape(step['name']), label)
            self.assertEqual(plan.res_model, 'project.task')
            self.assertFalse(plan.company_id)
            self.assertEqual(line.milestone_name, step['milestone'], label)
            self.assertEqual((line.basis, line.offset_days), ('prev', 1) if index else ('start', 0), label)
            self.assertEqual(plan.step_role, {'地政士': 'manager', '助理': 'assistant'}[step['role']], label)
            self.assertEqual(plan.duration_days, step['days'], label)
            self.assertEqual(html2plaintext(plan.step_note).strip(), '應備文件：%s' % step['docs'], label)
            self.assertEqual([
                (todo.summary, {'project_manager': '地政士', 'project_assistant': '助理'}[todo.responsible_type],
                 todo.delay_count, todo.urgency == 'urgent') for todo in plan.template_ids.sorted('sequence')
            ], step['todos'], label)
            self.assertEqual(set(plan.template_ids.mapped(lambda t: (t.delay_unit, t.delay_from))),
                             {('workdays', 'after_plan_date')}, label)

    def test_same_step_name_means_same_content(self):
        """名稱完全相同的步驟共用一份；清單上不可有兩份同名的範本。"""
        names = self._ours('mail.activity.plan').mapped('name')
        self.assertEqual(len(names), len(set(names)))

    def test_stages(self):
        leads = self._ours('crm.stage').sorted('sequence')
        self.assertEqual(leads.mapped('name'), ['初次諮詢', '已報價', '報價調整', '已委任'])
        self.assertEqual(leads.filtered('is_won').mapped('name'), ['已委任'])
        cases = self._ours('project.project.stage').sorted('sequence')
        self.assertEqual(cases.mapped('name'), self.spec['tables']['案件'])
        self.assertEqual(cases.mapped('progress_state'), ['running', 'running', 'paused', 'closed', 'closed'])
        steps = self._ours('project.task.type').sorted('sequence')
        self.assertEqual(['%s %s' % (s.name, s.step_state) for s in steps], self.spec['tables']['步驟'])
        self.assertFalse(steps.user_id)

    def test_sources_and_lost_reasons(self):
        Source = self.env['utm.source']
        for name in self.spec['tables']['來源']:
            self.assertEqual(Source.search_count([('name', '=', name)]), 1, name)
        self.assertFalse(self._ours('utm.source').filtered(lambda s: '[' in s.name), '和既有來源同名會被加上編號')
        self.assertEqual(self._ours('crm.lost.reason').mapped('name'), self.spec['tables']['未委任原因'])

    def test_services(self):
        products = self._ours('product.product')
        self.assertEqual({p.name: p.lst_price for p in products}, self.spec['services'])
        self.assertEqual(set(products.mapped('type')), {'service'})
        self.assertTrue(all(p.sale_ok and not p.purchase_ok for p in products))


@tagged('post_install', '-at_install')
class TestLandApply(LandData):
    """以承辦帳號套用；2026-12-21（一）開始，12/25 與 1/1 休假。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        freezer = freeze_time('2026-12-21 02:00:00')
        freezer.start()
        cls.addClassCleanup(freezer.stop)
        group = MODULE + '.group_land_user'
        cls.handler, cls.agent = (
            new_test_user(cls.env, login, groups=group, email='%s@example.com' % login, tz='Asia/Taipei')
            for login in ('data_handler', 'data_agent'))
        cls.env['resource.calendar.leaves'].search([]).unlink()
        cls.env['resource.calendar.leaves'].create([{
            'name': str(day), 'calendar_id': cls.env.company.resource_calendar_id.id,
            'company_id': cls.env.company.id,
            'date_from': datetime.combine(day, datetime.min.time()) - timedelta(hours=8),
            'date_to': datetime.combine(day, datetime.max.time()).replace(microsecond=0) - timedelta(hours=8),
        } for day in HOLIDAYS])

    def _apply(self, case, mode=None, template=None):
        # 通用範本用一個沒有自己範本、同大類也沒有的案由來套
        type_name = '其他業務' if case == '（通用）' else case
        project = self.env['project.project'].with_user(self.handler).create({
            'name': case, 'user_id': self.agent.id, 'assistant_id': self.handler.id,
            'project_type_id': self.env['dobtor.project.type'].search([
                ('name', '=', type_name), ('id', 'in', self._ours('dobtor.project.type').ids)]).id})
        action = project.action_apply_project_template()
        wizard = self.env[action['res_model']].with_user(self.handler).browse(action['res_id'])
        self.assertEqual(wizard.template_id, self._template(case), '預設帶立案時預設的那份')
        self.assertEqual(wizard.todo_mode, 'turn')
        if template:
            wizard.template_id = template
        if mode:
            wizard.todo_mode = mode
        wizard.date_start = date(2026, 12, 21)
        wizard.action_apply()
        self.env.flush_all()
        self.env.invalidate_all()
        return project

    def _local(self, moment):
        return fields.Datetime.context_timestamp(self.env['res.users'].with_context(tz='Asia/Taipei'), moment).date()

    def _check(self, project, steps, mode, case):
        tasks = project._step_tasks()
        self.assertEqual(len(tasks), len(steps), case)
        milestones = defaultdict(list)
        previous = self.env['project.task']
        for index, (task, step, (start, end)) in enumerate(zip(tasks, steps, schedule(steps))):
            label = '%s / %s' % (case, step['name'])
            self.assertTrue(task.name.startswith(step['name']), label)
            self.assertEqual(self._local(task._step_due()), end, label)
            if 'date_start' in task._fields:
                self.assertEqual(self._local(task['date_start']), start, label)
            self.assertEqual(task.milestone_id.name, step['milestone'], label)
            milestones[step['milestone']].append(end)
            self.assertEqual(task.user_ids, self.agent if step['role'] == '地政士' else self.handler, label)
            # 裝了甘特圖時由前置任務紀錄同步過來
            self.assertEqual(task.depend_on_ids, previous, label)
            self.assertEqual(task.stage_id.step_state, 'todo' if index else 'doing', '只有第一步進行中')
            todos = self.env['mail.activity'].search(
                [('res_model', '=', 'project.task'), ('res_id', '=', task.id)], order='id')
            expected = step['todos'] if mode == 'all' or (mode == 'turn' and not index) else []
            self.assertEqual([(t.summary, t.user_id, t.date_deadline, t.urgency) for t in todos], [
                (name, self.agent if who == '地政士' else self.handler, workday_add(start, days),
                 'urgent' if urgent else 'standard') for name, who, days, urgent in expected], label)
            previous = task
        self.assertEqual({m.name: m.deadline for m in project.milestone_ids},
                         {name: max(ends) for name, ends in milestones.items()}, '同名里程碑只有一個')

    def test_example_in_the_spec(self):
        """規格 04 的例子：備證 12/22 到 01/06，跳過 12/25 與 01/01。"""
        self.assertEqual(schedule(self.spec['cases']['一般買賣']['steps'])[1], (date(2026, 12, 22), date(2027, 1, 6)))
        project = self._apply('一般買賣')
        self.assertEqual(self._local(project._step_tasks()[1]._step_due()), date(2027, 1, 6))
        self.assertEqual(project.milestone_ids.sorted('deadline').mapped('name'),
                         ['第一期 簽約款', '第二期 備證用印款', '第三期 完稅款', '第四期 尾款與點交'])

    def test_all_case_types(self):
        for case, expected in self.spec['cases'].items():
            if case.endswith('（停用）'):
                continue
            with self.subTest(case=case):
                self._check(self._apply(case), expected['steps'], 'turn', case)

    def test_todo_modes(self):
        for case in ('一般買賣', '一般繼承'):
            for mode in ('all', 'none'):
                with self.subTest(case=case, mode=mode):
                    self._check(self._apply(case, mode), self.spec['cases'][case]['steps'], mode, case)

    def test_sale_without_loan(self):
        project = self._apply('一般買賣', 'all', self._template('一般買賣', default=False))
        steps = [dict(step) for step in self.spec['cases']['一般買賣']['steps']]
        steps[4]['name'] = '送件：所有權移轉'
        self._check(project, steps, 'all', '買賣（無貸款）')
        self.assertNotRegex(' '.join(project.task_ids.mapped('name')), '抵押|貸款')

    def test_same_category_shares_templates(self):
        """代碼表的細部案由不必各自有範本：同大類的範本都能套用，沒有的用通用範本。"""
        Type = self.env['dobtor.project.type']

        def offered(name):
            project_type = Type.search([('name', '=', name), ('id', 'in', self._ours('dobtor.project.type').ids)])
            self.assertEqual(len(project_type), 1, name)
            return project_type.with_user(self.handler)._available_templates()
        sale = offered('親屬買賣')
        self.assertEqual(sale[:1], self._template('一般買賣'), '同大類的預設排最前面')
        self.assertIn(self._template('一般買賣', default=False), sale)
        self.assertEqual(sale[-1:], self._template('（通用）'), '通用的排最後')
        self.assertEqual(offered('遺囑規劃'), self._template('（通用）'), '家族傳承沒有登記流程')
        self.assertEqual(offered('遺產稅')[:1], self._template('房地合一稅'))
        self.assertLessEqual(self._template('抵押權設定') | self._template('抵押權塗銷'), offered('抵押權內容變更'))
        self.assertNotIn(self._template('交換（停用）'), offered('其他業務'), '停用的範本不提供')
        # 代碼或大類名稱都找得到案由
        self.assertIn('親屬買賣', [name for _id, name in Type.with_user(self.handler).name_search('A 買賣')])
        self.assertIn('遺產稅', [name for _id, name in Type.with_user(self.handler).name_search('不動產稅務')])

