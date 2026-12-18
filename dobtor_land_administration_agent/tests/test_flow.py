# -*- coding: utf-8 -*-
"""地政流程：用安裝時的範本資料，以承辦（非管理員）身分走「套用範本 → 交辦 → 完成」。

各功能的細節測試在提供功能的模組；這裡只測接在一起、而且用承辦帳號時仍然成立的部分。
"""
from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, freeze_time, new_test_user, tagged

L = 'dobtor_land_administration_agent.'
START = date(2026, 12, 21)  # 週一
HOLIDAYS = (date(2026, 12, 25), date(2027, 1, 1))


class LandFlow(TransactionCase):
    """共用準備與操作，沒有測試。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        cls.assistant, cls.agent, cls.outsider = (
            new_test_user(cls.env, login, groups=L + 'group_land_user', email='%s@example.com' % login, tz='Asia/Taipei')
            for login in ('flow_assistant', 'flow_agent', 'flow_outsider'))
        cls.boss = new_test_user(
            cls.env, 'flow_boss', groups=L + 'group_land_manager', email='flow_boss@example.com', tz='Asia/Taipei')
        calendar = cls.env['resource.calendar'].create({
            'name': 'Mon-Fri', 'tz': 'Asia/Taipei', 'company_id': cls.env.company.id})
        calendar.global_leave_ids.unlink()
        cls.env.company.resource_calendar_id = calendar
        cls.env['resource.calendar.leaves'].create([{
            'name': 'Holiday', 'calendar_id': calendar.id, 'company_id': cls.env.company.id,
            'date_from': '%s 16:00:00' % (day - timedelta(days=1)), 'date_to': '%s 15:59:59' % day,
        } for day in HOLIDAYS])
        cls.sale = cls.env.ref(L + 'case_type_sale')
        cls.inheritance = cls.env.ref(L + 'case_type_inheritance')

    def _role(self, name):
        role = self.env['project.party.role'].with_context(lang='en_US').search([('name', '=', name)], limit=1)
        self.assertTrue(role, name)
        return role

    def _partner(self, name):
        return self.env['res.partner'].create({'name': name})

    def _consult(self, name, partner, case_type=None, user=None):
        user = user or self.assistant
        return self.env['crm.lead'].with_user(user).with_context(land_ui=True).create({
            'name': name, 'type': 'opportunity', 'partner_id': partner.id, 'user_id': user.id,
            'project_type_id': (case_type or self.sale).id})

    def _engage(self, lead):
        return self.env['project.project'].with_user(lead.env.user).browse(lead.action_engage()['res_id'])

    def _case(self, name='Case', partner=None, case_type=None, **vals):
        case = self._engage(self._consult(name, partner or self._partner('%s client' % name), case_type))
        case.write({'user_id': self.agent.id, 'assistant_id': self.assistant.id, 'date_start': START,
                    'date': date(2027, 12, 31), **vals})
        return case

    def _apply(self, case, **vals):
        """套用案由的預設範本，回傳步驟。"""
        wizard = self.env['dobtor.project.template.apply'].with_user(case.env.user).browse(
            case.action_apply_project_template()['res_id'])
        wizard.write(vals)
        wizard.action_apply()
        self.env.invalidate_all()
        return case._step_tasks()

    def _todos(self, record):
        return self.env['mail.activity'].with_user(record.env.user).search(
            [('res_model', '=', record._name), ('res_id', '=', record.id)], order='id')

    def _counts(self, steps):
        self.env.invalidate_all()
        return [len(self._todos(step)) for step in steps]

    def _states(self, steps):
        return [step.stage_id.step_state for step in steps]

    def _complete(self, todo):
        """和畫面一樣：按完成，再按完成視窗的按鈕。"""
        action = todo.with_context(land_ui=True).action_done_wizard()
        self.env[action['res_model']].with_user(todo.env.user).with_context(**action['context']).create({}).action_done()
        self.env.invalidate_all()

    def _finish(self, step):
        for todo in self._todos(step):
            self._complete(todo)
        step.action_step_done()
        self.env.invalidate_all()

    def _open(self, action, user=None):
        return Form(self.env[action['res_model']].with_user(user or self.assistant).with_context(**action['context']),
                    view=action['views'][0][0])

    def _delegate(self, form):
        return self.env['mail.activity'].with_user(self.assistant).browse(
            form.save().action_create_todo()['infos']['activity_id'])


@tagged('post_install', '-at_install')
@freeze_time('2026-12-21 02:00:00')
class TestLandFlow(LandFlow):

    def test_step_lifecycle(self):
        """只建第一步的待辦；有待辦時擋下；完成後提示確認步驟；按完成才輪到下一步。"""
        case = self._case()
        steps = self._apply(case)
        expected = [len(step.activity_plan_id.template_ids) for step in steps]
        self.assertTrue(all(expected), '前提：範本的每個步驟都有待辦')
        self.assertEqual(self._counts(steps), [expected[0]] + [0] * 6)
        self.assertEqual(self._todos(steps[0]).user_id, self.agent | self.assistant, '依角色分派')
        with self.assertRaisesRegex(UserError, str(expected[0])):
            steps[0].action_step_done()
        for todo in self._todos(steps[0]):
            self.assertEqual(case.next_activity_id, todo)
            self._complete(todo)
        self.assertFalse(case.next_activity_id)
        self.assertIn(steps[0].name, case.next_summary)
        self.assertEqual(self._counts(steps), [0] * 7, '待辦都完成不等於步驟完成')
        steps[0].action_step_done()
        self.assertEqual(self._counts(steps), [0, expected[1]] + [0] * 5)
        self.assertEqual(self._states(steps), ['done', 'doing'] + ['todo'] * 5)
        self.assertEqual(case.step_progress, '1 / 7')

    def test_all_at_once(self):
        """一次套用：只有第一步進行中；輪到下一步時不重複建立。"""
        steps = self._apply(self._case(), todo_mode='all')
        expected = [len(step.activity_plan_id.template_ids) for step in steps]
        self.assertEqual(self._counts(steps), expected)
        self.assertEqual(self._states(steps), ['doing'] + ['todo'] * 6)
        self._finish(steps[0])
        self.assertEqual(self._counts(steps), [0] + expected[1:], '已建立的不重複')
        self.assertEqual(self._states(steps), ['done', 'doing'] + ['todo'] * 5)

    def test_delegate_targets(self):
        """交辦視窗：預設目前步驟；不選步驟掛案件；從步驟交辦掛該步驟。"""
        case = self._case()
        steps = self._apply(case)
        self._finish(steps[0])
        other = self._case('Other')
        form = self._open(case.with_context(land_ui=True).action_delegate_activity())
        self.assertEqual(form.task_id, steps[1])
        form.summary = 'On the current step'
        todo = self._delegate(form)
        self.assertEqual((todo.res_model, todo.res_id, todo.project_id), ('project.task', steps[1].id, case))
        form = self._open(case.with_context(land_ui=True).action_delegate_activity())
        form.summary, form.task_id = 'On the case', self.env['project.task']
        todo = self._delegate(form)
        self.assertEqual((todo.res_model, todo.res_id, todo.project_id), ('project.project', case.id, case))
        form = self._open(steps[3].with_context(land_ui=True).action_delegate_activity())
        form.summary = 'On the fourth step'
        todo = self._delegate(form)
        self.assertEqual((todo.res_model, todo.res_id, todo.project_id), ('project.task', steps[3].id, case))
        self.assertFalse(self._todos(other), '別的案件不受影響')

    def test_handler_keeps_parties_in_consultation(self):
        """立案後，承辦仍可在諮詢維護同一份關係人。"""
        lead = self._consult('Keep', self._partner('Keep client'))
        case = self._engage(lead)
        with Form(lead, view=L + 'consult_view_form') as form:
            with form.project_party_ids.new() as line:
                line.contact_name = 'Opposite side'
                line.role_id = self._role('相對人')
        self.assertIn('Opposite side', case.party_ids.mapped('contact_name'))
        case.write({'party_ids': [Command.create({'contact_name': 'From case', 'role_id': self._role('代理人').id})]})
        self.env.invalidate_all()
        self.assertIn('From case', lead.project_party_ids.mapped('contact_name'))
