# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, freeze_time, new_test_user, tagged

START = date(2026, 12, 21)  # 週一


@tagged('post_install', '-at_install')
@freeze_time('2026-12-21 02:00:00')
class TestProjectStep(TransactionCase):
    """套用步驟範本、三種交辦方式、單一步驟套用、完成步驟。一律用非管理員操作。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        # 承辦：一般專案使用者，另外給修改專案的權限（行業模組的承辦群組就是這樣給）
        cls.editor_group = cls.env['res.groups'].create({'name': 'Project editors'})
        cls.env['ir.model.access'].create({
            'name': 'project editors', 'model_id': cls.env.ref('project.model_project_project').id,
            'group_id': cls.editor_group.id, 'perm_read': True, 'perm_write': True, 'perm_create': False,
            'perm_unlink': False})
        common = 'base.group_user,project.group_project_user'
        cls.boss = new_test_user(cls.env, login='step_boss', email='step_boss@example.com', tz='Asia/Taipei', groups=common)
        cls.helper = new_test_user(cls.env, login='step_helper', email='step_helper@example.com', tz='Asia/Taipei', groups=common)
        cls.helper.groups_id = [Command.link(cls.editor_group.id)]
        cls.plain = new_test_user(cls.env, login='step_plain', email='step_plain@example.com', tz='Asia/Taipei', groups=common)
        cls.assertFalse(cls, cls.helper.has_group('project.group_project_manager'))

        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Mon-Fri', 'tz': 'Asia/Taipei', 'company_id': cls.env.company.id})
        cls.calendar.global_leave_ids.unlink()
        cls.env.company.resource_calendar_id = cls.calendar
        for day in (date(2026, 12, 25), date(2027, 1, 1)):
            cls.env['resource.calendar.leaves'].create({
                'name': 'Holiday', 'calendar_id': cls.calendar.id, 'company_id': cls.env.company.id,
                'date_from': '%s 16:00:00' % (day - timedelta(days=1)), 'date_to': '%s 15:59:59' % day})

        cls.type = cls.env['dobtor.project.type'].create({'name': 'Sale'})
        cls.plans = cls.env['mail.activity.plan']
        # 步驟名稱、負責、天數、待辦數
        for name, role, days, todos in (('Sign', 'manager', 1, 2), ('Prepare', 'assistant', 10, 3),
                                        ('File', 'assistant', 2, 1), ('Hand over', 'manager', 1, 0)):
            cls.plans |= cls.env['mail.activity.plan'].create({
                'name': name, 'res_model': 'project.task', 'company_id': False, 'step_role': role,
                'duration_days': days, 'step_note': '<p>How to %s</p>' % name,
                'template_ids': [Command.create({
                    'summary': '%s %s' % (name, i), 'delay_count': i, 'delay_unit': 'workdays',
                    'delay_from': 'after_plan_date', 'urgency': 'urgent' if i == 1 else 'standard',
                    'responsible_type': 'project_assistant' if i % 2 else 'project_manager',
                }) for i in range(todos)]})
        cls.template = cls.env['dobtor.project.template'].create({
            'name': 'Standard', 'project_type_id': cls.type.id, 'is_default': True, 'line_ids': [
                Command.create({'plan_id': plan.id, 'milestone_name': milestone,
                                'basis': 'prev' if index else 'start', 'offset_days': 1 if index else 0})
                for index, (plan, milestone) in enumerate(zip(cls.plans, ('First', 'Second', 'Second', False)))]})
        cls.project = cls._project('Case')
        cls.has_gantt = 'date_start' in cls.env['project.task']._fields

    @classmethod
    def _project(cls, name, **vals):
        return cls.env['project.project'].create({
            'name': name, 'project_type_id': cls.type.id, 'user_id': cls.boss.id, 'assistant_id': cls.helper.id,
            'company_id': cls.env.company.id, 'date_start': START, 'date': date(2027, 12, 31), **vals})

    def _wizard(self, project=None, user=None, **vals):
        project = (project or self.project).with_user(user or self.helper)
        wizard = self.env['dobtor.project.template.apply'].with_user(user or self.helper).browse(
            project.action_apply_project_template()['res_id'])
        if vals:
            wizard.write(vals)
        return wizard

    def _apply(self, project=None, exclude=(), **vals):
        project = project or self.project
        wizard = self._wizard(project, **vals)
        for index in exclude:
            wizard.line_ids[index].apply_todo = False
        wizard.action_apply()
        self.env.invalidate_all()
        return project.with_user(self.helper)._step_tasks()

    def _todos(self, task, done=False):
        return self.env['mail.activity'].with_context(active_test=not done).search(
            [('res_model', '=', 'project.task'), ('res_id', '=', task.id)], order='id')

    def _counts(self, steps):
        self.env.invalidate_all()
        return steps.mapped(lambda t: len(self._todos(t)))

    def _states(self, steps):
        return steps.mapped(lambda t: t.stage_id.step_state)

    def _finish(self, step):
        for todo in self._todos(step):
            todo.sudo()._action_done()
        self.env.invalidate_all()
        step.action_step_done()
        self.env.invalidate_all()

    def _local(self, value):
        return fields.Date.context_today(self.project.with_user(self.helper), value)

    # ===== 4.3 預覽 =====

    def test_preview(self):
        wizard = self._wizard()
        self.assertEqual((wizard.template_id, wizard.todo_mode, wizard.date_start), (self.template, 'turn', START))
        self.assertEqual((wizard.user_id, wizard.assistant_id), (self.boss, self.helper))
        lines = wizard.line_ids
        self.assertEqual(lines.mapped('plan_id.name'), ['Sign', 'Prepare', 'File', 'Hand over'])
        # 規格的例子：12/21 開始，備證 12/22～1/6，跳過 12/25 與 1/1
        self.assertEqual(lines.mapped(lambda l: (l.date_start, l.date_end)), [
            (START, START), (date(2026, 12, 22), date(2027, 1, 6)),
            (date(2027, 1, 7), date(2027, 1, 8)), (date(2027, 1, 11), date(2027, 1, 11))])
        self.assertEqual(lines.mapped('user_id.login'), ['step_boss', 'step_helper'])
        self.assertEqual([l.user_id for l in lines], [self.boss, self.helper, self.helper, self.boss])
        self.assertEqual(lines.mapped('todo_count'), [2, 3, 1, 0])
        self.assertEqual(lines.mapped('apply_todo'), [True, True, True, False])
        self.assertTrue(all(lines.mapped('selected')) and not any(lines.mapped('exists')))

    def test_defaults_of_calling_action_are_ignored(self):
        """清單動作的 default_user_id 不可清掉專案的負責人，也不可變成待辦的負責人。"""
        context = {'default_user_id': False, 'default_date_start': '2020-01-01', 'default_name': 'X'}
        project = self.project.with_user(self.helper).with_context(**context)
        wizard = self.env['dobtor.project.template.apply'].with_user(self.helper).with_context(**context).browse(
            project.action_apply_project_template()['res_id'])
        self.assertEqual((wizard.user_id, wizard.date_start), (self.boss, START))
        wizard.action_apply()
        self.env.invalidate_all()
        self.assertEqual(self.project.user_id, self.boss)
        steps = self.project._step_tasks()
        self.assertEqual(steps[0].name, 'Sign')
        self.assertEqual(self._todos(steps[0])[0].user_id, self.boss)

    def test_form_recompute_and_save(self):
        """在視窗改開始日、負責人、範本：明細跟著變，存檔後唯讀欄位沒有遺失。"""
        other = self.template.copy({'name': 'Short', 'line_ids': [Command.create({'plan_id': self.plans[2].id, 'basis': 'start', 'offset_days': 0})]})
        wizard = self._wizard()
        with Form(wizard) as form:
            form.date_start = '2026-12-26'
            form.user_id = self.plain
            with form.line_ids.edit(1) as line:
                self.assertEqual(fields.Date.to_date(line.date_start), date(2026, 12, 29))
                line.selected = False
        self.assertEqual([l.user_id for l in wizard.line_ids], [self.plain, self.helper, self.helper, self.plain])
        self.assertEqual(wizard.line_ids.mapped('selected'), [True, False, True, True])
        with Form(wizard) as form:
            form.template_id = other
        line = wizard.line_ids
        self.assertEqual((line.plan_id, line.selected, line.date_start), (self.plans[2], True, date(2026, 12, 28)))
        wizard.action_apply()
        self.assertEqual(self.project.task_ids.mapped('name'), ['File'])
        self.assertEqual(self.project.user_id, self.plain, '負責人寫回專案')

    def test_default_template(self):
        self.template.is_default = False
        general = self.env['dobtor.project.template'].create({'name': 'A general', 'is_default': True})
        self.assertEqual(self._wizard().template_id, self.template, '同類型的優先於通用的')
        other_type = self.env['dobtor.project.type'].create({'name': 'Other'})
        self.assertEqual(self._wizard(self._project('O', project_type_id=other_type.id)).template_id, general)

    # ===== 4.3 建立 =====

    def test_apply_creates_steps(self):
        steps = self._apply()
        self.assertEqual(steps.mapped('name'), ['Sign', 'Prepare', 'File', 'Hand over'])
        self.assertEqual(steps.activity_plan_id, self.plans)
        self.assertEqual([t.user_ids for t in steps], [self.boss, self.helper, self.helper, self.boss])
        self.assertIn('How to Sign', steps[0].description)
        self.assertEqual(steps.mapped(lambda t: self._local(t._step_due())),
                         [START, date(2027, 1, 6), date(2027, 1, 8), date(2027, 1, 11)])
        if self.has_gantt:
            self.assertEqual(self._local(steps[1].date_start), date(2026, 12, 22))
            self.assertTrue(all(steps.mapped('on_gantt')))
            self.assertEqual(self.project.schedule_start, steps[0].date_start, '沒有開始日的甘特圖會停在計劃模式')
        # 先後關係
        self.assertFalse(steps[0].depend_on_ids)
        self.assertEqual([t.depend_on_ids for t in steps[1:]], [steps[0], steps[1], steps[2]])
        if 'project.task.predecessor' in self.env:
            self.assertEqual(steps[1].predecessor_ids.parent_task_id, steps[0])
        self.assertEqual(steps.mapped('state'), ['01_in_progress'] + ['04_waiting_normal'] * 3)
        # 里程碑同名合併，日期取最後一步
        milestones = self.project.milestone_ids.sorted('deadline')
        self.assertEqual(milestones.mapped(lambda m: (m.name, m.deadline)),
                         [('First', START), ('Second', date(2027, 1, 8))])
        self.assertEqual([t.milestone_id.name for t in steps], ['First', 'Second', 'Second', False])
        self.assertTrue(self.project.allow_milestones and self.project.allow_task_dependencies)

    def test_project_period(self):
        """沒填期間時由最後一步決定；已填的不改。"""
        project = self._project('No period', date_start=False, date=False)
        self._apply(project)
        self.assertEqual((project.date_start, project.date), (START, date(2027, 1, 11)))
        self._apply()
        self.assertEqual((self.project.date_start, self.project.date), (START, date(2027, 12, 31)))

    def test_existing_milestone(self):
        later, earlier = self.env['project.milestone'].create([
            {'name': 'First', 'project_id': self.project.id, 'deadline': '2027-06-30'},
            {'name': 'Second', 'project_id': self.project.id, 'deadline': '2026-12-01'}])
        steps = self._apply()
        self.assertEqual(self.project.milestone_ids, later | earlier)
        self.assertEqual((later.deadline, earlier.deadline), (date(2027, 6, 30), date(2027, 1, 8)))
        self.assertEqual(steps[0].milestone_id, later)

    def test_parallel_step_has_no_dependency(self):
        self.template.line_ids[2].write({'basis': 'start', 'offset_days': 2})
        steps = self._apply()
        by_name = {t.name: t for t in steps}
        self.assertFalse(by_name['File'].depend_on_ids)
        self.assertEqual(by_name['Hand over'].depend_on_ids, by_name['File'])
        self.assertEqual(self._local(by_name['File']._step_due()), date(2026, 12, 24))

    def test_reapply_does_not_duplicate(self):
        self._apply()
        wizard = self._wizard()
        self.assertTrue(all(wizard.line_ids.mapped('exists')))
        self.assertFalse(any(wizard.line_ids.mapped('selected')))
        with self.assertRaises(UserError):
            wizard.action_apply()
        self.assertEqual(len(self.project._step_tasks()), 4)

    def test_double_click(self):
        """兩個視窗先後套用：第二個不再建立。"""
        first, second = self._wizard(), self._wizard()
        first.action_apply()
        with self.assertRaises(UserError):
            second.action_apply()
        self.assertEqual(len(self.project._step_tasks()), 4)

    def test_missing_step_is_added_after_existing(self):
        """同名的既有步驟算「已有」；補上的步驟接在它後面。"""
        existing = self.env['project.task'].create({'name': 'Prepare', 'project_id': self.project.id,
                                                    'date_deadline': '2026-12-30 09:00:00'})
        if self.has_gantt:
            existing.write({'date_start': '2026-12-28 01:00:00', 'date_end': '2026-12-30 09:00:00'})
        wizard = self._wizard()
        self.assertEqual(wizard.line_ids.mapped('exists'), [False, True, False, False])
        self.assertEqual(wizard.line_ids[2].date_start, date(2026, 12, 31), '接在既有步驟實際的日期之後')
        wizard.action_apply()
        steps = {t.name: t for t in self.project._step_tasks()}
        self.assertEqual(len(steps), 4)
        self.assertEqual(steps['File'].depend_on_ids, existing)
        self.assertFalse(existing.activity_plan_id, '輪到時再套用：不動既有步驟')

    def test_unselected_step_is_skipped(self):
        wizard = self._wizard()
        wizard.line_ids[1].selected = False
        wizard.action_apply()
        steps = self.project._step_tasks()
        self.assertEqual(steps.mapped('name'), ['Sign', 'File', 'Hand over'])
        self.assertEqual(steps[1].depend_on_ids, steps[0])

    # ===== 階段 =====

    def test_standard_stages(self):
        # 行業模組可能在選類型時就給了階段
        self.project.type_ids = False
        self.env['project.task.type'].search([('step_state', '!=', False)]).step_state = False
        steps = self._apply()
        stages = self.project.type_ids.sorted()
        self.assertEqual(stages.mapped('step_state'), ['todo', 'doing', 'wait_customer', 'wait_third', 'done'])
        self.assertEqual(stages[0].with_context(lang='en_US').name, 'Not Started')
        self.assertFalse(stages.user_id, '共用階段，不是個人階段')
        self.assertEqual([t.stage_id.step_state for t in steps], ['doing', 'todo', 'todo', 'todo'])
        other = self._project('Second')
        self._apply(other)
        self.assertEqual(other.type_ids, self.project.type_ids, '沿用同一組，不重複建立')

    def test_project_with_own_stages_is_untouched(self):
        own = self.env['project.task.type'].create({'name': 'Mine', 'user_id': False})
        self.project.type_ids = own
        steps = self._apply()
        self.assertEqual(self.project.type_ids, own)
        self.assertEqual(steps.stage_id, own)
        self.assertEqual(steps.mapped('step_started'), [True, False, False, False])
        self._finish(steps[0])
        self.assertEqual((steps[0].state, steps[0].stage_id), ('1_done', own), '沒有步驟狀態時以 state 為準')
        self.assertEqual(steps[1].step_started, True)

    # ===== 權限 =====

    def test_user_without_project_write_is_blocked(self):
        with self.assertRaises(AccessError):
            self._wizard(user=self.plain)
        wizard = self.env['dobtor.project.template.apply'].with_user(self.plain).create({'project_id': self.project.id})
        with self.assertRaises(AccessError):
            wizard.action_apply()
        self.assertFalse(self.project._step_tasks())

    # ===== 4.4 三種交辦方式 =====

    def test_mode_turn(self):
        steps = self._apply()
        self.assertEqual(self._counts(steps), [2, 0, 0, 0])
        self.assertEqual([t.stage_id.step_state for t in steps], ['doing', 'todo', 'todo', 'todo'])
        self.assertEqual([t.todo_applied for t in steps], [True, False, False, False])
        first, second = self._todos(steps[0])
        self.assertEqual((first.user_id, second.user_id), (self.boss, self.helper))
        self.assertEqual((first.urgency, second.urgency), ('standard', 'urgent'))
        self.assertEqual((first.date_deadline, second.date_deadline), (START, date(2026, 12, 22)))
        self.assertEqual(first.project_id, self.project)

    def test_mode_all(self):
        steps = self._apply(todo_mode='all')
        self.assertEqual(self._counts(steps), [2, 3, 1, 0])
        self.assertEqual([t.stage_id.step_state for t in steps], ['doing', 'todo', 'todo', 'todo'], '只有第一步進行中')
        self.assertEqual(self._todos(steps[1]).mapped('date_deadline'),
                         [date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)], '從各步驟的開始日起算')

    def test_mode_all_with_exclusion(self):
        steps = self._apply(todo_mode='all', exclude=[1])
        self.assertEqual(self._counts(steps), [2, 0, 1, 0])
        self._finish(steps[0])
        self.assertEqual(self._counts(steps), [0, 0, 1, 0], '排除的步驟輪到時也不自動建立')
        self.assertEqual(steps[1].stage_id.step_state, 'doing')

    def test_mode_none(self):
        steps = self._apply(todo_mode='none')
        self.assertEqual(self._counts(steps), [0, 0, 0, 0])
        self.assertEqual(steps[0].stage_id.step_state, 'doing')
        self._finish(steps[0])
        self.assertEqual(self._counts(steps), [0, 0, 0, 0])

    def test_backfill(self):
        """先不套用，之後再開視窗一次補套；已套過的不重複。"""
        steps = self._apply(todo_mode='none')
        steps[1]._step_apply_todos()
        wizard = self._wizard()
        self.assertFalse(any(wizard.line_ids.mapped('apply_todo')), '輪到時再套用：不補既有步驟')
        wizard.todo_mode = 'all'
        self.assertEqual(wizard.line_ids.mapped('apply_todo'), [True, False, True, False])
        wizard.action_apply()
        self.assertEqual(self._counts(steps), [2, 3, 1, 0])
        self.assertEqual(len(self.project._step_tasks()), 4)
        self.assertEqual([t.stage_id.step_state for t in steps], ['doing', 'todo', 'todo', 'todo'])
        again = self._wizard(todo_mode='all')
        with self.assertRaises(UserError):
            again.action_apply()

    def test_backfill_manual_task_keeps_same_named_todo(self):
        task = self.env['project.task'].create({'name': 'File', 'project_id': self.project.id,
                                                'date_deadline': '2027-01-08 09:00:00'})
        self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('project.task'), 'res_id': task.id,
            'summary': 'File 0', 'user_id': self.helper.id})
        self._apply(todo_mode='all')
        self.assertEqual(task.activity_plan_id, self.plans[2])
        self.assertEqual(self._todos(task).mapped('summary'), ['File 0'])
        self.assertTrue(task.todo_applied)

    def test_past_start_uses_today(self):
        steps = self._apply(date_start=date(2026, 12, 14))
        self.assertEqual(self._local(steps[0]._step_due()), date(2026, 12, 14))
        self.assertEqual(self._todos(steps[0]).mapped('date_deadline'), [START, START], '已經過去的用今天')

    def test_several_todos_for_someone_not_following(self):
        """步驟由負責人做，但有兩件以上待辦交給還沒追蹤專案的協辦。

        舊版核心（正式站 20250428）批次建立會重複加入追蹤者而失敗；要用那個版本跑才抓得到。
        """
        self.plans[0].template_ids.responsible_type = 'project_assistant'
        self._wizard(todo_mode='turn').action_apply()
        step = self.project._step_tasks()[0]
        self.assertEqual(step.user_ids, self.boss)
        todos = self.env['mail.activity'].search([('res_model', '=', 'project.task'), ('res_id', '=', step.id)])
        self.assertEqual((len(todos), todos.user_id), (2, self.helper))
        self.assertEqual(len(step.message_follower_ids.filtered(lambda f: f.partner_id == self.helper.partner_id)), 1)

    def test_role_without_user_is_unassigned(self):
        steps = self._apply(assistant_id=False)
        self.assertFalse(self.project.assistant_id)
        self.assertFalse(steps[1].user_ids)
        self.assertEqual([t.user_id for t in self._todos(steps[0])], [self.boss, self.env['res.users']])

    # ===== 4.4 單一步驟 =====

    def _step_wizard(self, step, **vals):
        wizard = self.env['dobtor.activity.plan.apply'].with_user(self.plain).browse(
            step.with_user(self.plain).action_step_apply_plan()['res_id'])
        if vals:
            wizard.write(vals)
        return wizard

    def test_single_step(self):
        steps = self._apply()
        wizard = self._step_wizard(steps[2], date_start=date(2026, 12, 24))
        self.assertEqual(wizard.line_ids.mapped(lambda l: (l.summary, l.user_id, l.date_deadline, l.selected)),
                         [('File 0', self.boss, date(2026, 12, 24), True)])
        with Form(wizard) as form:
            form.plan_id = self.plans[1]
            with form.line_ids.edit(0) as line:
                line.selected = False
            with form.line_ids.edit(1) as line:
                self.assertEqual(fields.Date.to_date(line.date_deadline), date(2026, 12, 28), '跳過 12/25 與週末')
                line.user_id = self.plain
        wizard.action_apply()
        todos = self._todos(steps[2])
        self.assertEqual(todos.mapped('summary'), ['Prepare 1', 'Prepare 2'])
        self.assertEqual((todos[0].user_id, todos[0].urgency), (self.plain, 'urgent'))
        self.assertEqual(steps[2].activity_plan_id, self.plans[2])
        self.assertTrue(steps[2].todo_applied)

    def test_single_step_with_other_plan_not_repeated_on_turn(self):
        """套的是別的範本也算套過，輪到時不再自動套用自己的範本。"""
        steps = self._apply()
        self._step_wizard(steps[1], plan_id=self.plans[2].id).action_apply()
        self.assertEqual(self._todos(steps[1]).mapped('summary'), ['File 0'])
        self.assertEqual(steps[1].activity_plan_id, self.plans[1])
        self._finish(steps[0])
        self.assertEqual(steps[1].stage_id.step_state, 'doing')
        self.assertEqual(self._todos(steps[1]).mapped('summary'), ['File 0'])

    def test_single_step_not_repeated_on_turn(self):
        steps = self._apply()
        wizard = self._step_wizard(steps[1])
        wizard.line_ids[0].selected = False
        wizard.action_apply()
        self.assertEqual(self._counts(steps), [2, 2, 0, 0])
        self.assertEqual(steps[1].stage_id.step_state, 'todo', '個別套用不改變步驟狀態')
        self._finish(steps[0])
        self.assertEqual(self._counts(steps), [0, 2, 0, 0], '輪到時不重複建立')
        self.assertEqual(steps[1].stage_id.step_state, 'doing')

    def test_single_step_existing_todo(self):
        steps = self._apply()
        self._todos(steps[0])[0].sudo()._action_done()
        wizard = self._step_wizard(steps[0])
        self.assertEqual(wizard.line_ids.mapped('exists'), [True, True])
        self.assertEqual(wizard.line_ids.mapped('selected'), [False, False], '已完成的同名待辦也算已有')
        with self.assertRaises(UserError):
            wizard.action_apply()

    # ===== 4.5 完成步驟 =====

    def test_done_blocked_by_open_todos(self):
        steps = self._apply()
        with self.assertRaisesRegex(UserError, '2'):
            steps[0].action_step_done()
        self.assertNotEqual(steps[0].state, '1_done')
        self.assertFalse(steps[1].step_started)

    def test_done_starts_next(self):
        steps = self._apply()
        with freeze_time('2026-12-23 02:00:00'):
            self._finish(steps[0])
            self.assertEqual((steps[0].state, steps[0].stage_id.step_state), ('1_done', 'done'))
            self.assertEqual((steps[1].state, steps[1].stage_id.step_state), ('01_in_progress', 'doing'))
            self.assertEqual(self._counts(steps), [0, 3, 0, 0])
            self.assertEqual(self._todos(steps[1])[0].date_deadline, date(2026, 12, 23), '晚開始的從今天起算')
            self.assertEqual(self.project.step_progress, '1 / 4')
            self.assertTrue(steps[0].action_step_done())
            self.assertEqual(self._counts(steps), [0, 3, 0, 0], '重複按不重複建立')
            self._finish(steps[1])
            self._finish(steps[2])
            self._finish(steps[3])
        self.assertEqual(set(steps.mapped('state')), {'1_done'})
        self.assertFalse(self.project._current_step())

    def _drag_case(self):
        """套好範本的案件：(專案, 步驟, {步驟狀態: 階段})，用承辦身分。"""
        self._wizard(todo_mode='turn').action_apply()
        project = self.project.with_user(self.helper)
        return project, project._step_tasks(), {stage.step_state: stage for stage in project.type_ids}

    def _open_todos(self, task):
        Activity = self.env['mail.activity']
        return Activity.search([('res_model', '=', 'project.task'), ('res_id', '=', task.id)]
                               + Activity._project_todo_domain())

    def test_drag_to_done_is_blocked_by_open_todos(self):
        _project, steps, stages = self._drag_case()
        for vals in ({'stage_id': stages['done'].id}, {'state': '1_done'}):
            with self.assertRaisesRegex(UserError, 'open to-dos'), self.cr.savepoint():
                steps[0].write(vals)
        self.assertFalse(steps[0]._is_step_done())

    def test_drag_to_done_starts_next(self):
        """拖到完成階段與直接改狀態，結果都和「完成步驟」按鈕相同。"""
        project, steps, stages = self._drag_case()
        for index, vals in enumerate(({'stage_id': stages['done'].id}, {'state': '1_done'})):
            self._open_todos(steps[index]).sudo().unlink()
            steps[index].write(vals)
            self.assertEqual((steps[index].state, steps[index].stage_id), ('1_done', stages['done']))
            self.assertEqual(project._current_step(), steps[index + 1])
            self.assertTrue(steps[index + 1].step_started)
            self.assertEqual(steps[index + 1].stage_id, stages['doing'])
            self.assertEqual(len(self._open_todos(steps[index + 1])), [3, 1][index], '只建立一次')

    def test_cancelled_step_hands_over(self):
        """取消不必先做完待辦；它的待辦留著，但不再是專案的下一步。"""
        project, steps, stages = self._drag_case()
        left = self._open_todos(steps[0])
        self.assertIn(project.next_activity_id, left)
        steps[0].state = '1_canceled'
        self.assertEqual(self._open_todos(steps[0]), left)
        self.assertEqual(steps[1].stage_id, stages['doing'])
        self.assertIn(project.next_activity_id, self._open_todos(steps[1]))
        steps[0].state = '01_in_progress'  # 恢復後又算回來
        self.assertIn(project.next_activity_id, left)

    def test_reopen_either_way(self):
        _project, steps, stages = self._drag_case()
        step = steps[0]
        self._open_todos(step).sudo().unlink()
        for vals in ({'state': '01_in_progress'}, {'stage_id': stages['wait_customer'].id}):
            step.action_step_done()
            self.assertTrue(step._is_step_done())
            step.write(vals)
            self.assertFalse(step._is_step_done(), vals)
            self.assertNotEqual(step.state, '1_done')
        self.assertEqual(step.stage_id, stages['wait_customer'])

    def test_plain_project_is_not_a_flow(self):
        """沒有步驟狀態也沒有範本的一般專案：有待辦照樣可以完成任務，不會動到別的任務。"""
        project = self.env['project.project'].create({'name': 'Plain', 'privacy_visibility': 'employees'})
        stage = self.env['project.task.type'].create({'name': 'Any', 'project_ids': [Command.link(project.id)]})
        first, second = self.env['project.task'].with_user(self.helper).create([
            {'name': name, 'project_id': project.id, 'stage_id': stage.id} for name in ('A', 'B')])
        first.activity_schedule('mail.mail_activity_data_todo', summary='Open')
        first.state = '1_done'
        self.assertEqual(first.stage_id, stage)
        self.assertFalse(second.step_started)

    def test_all_todos_done_does_not_complete_step(self):
        steps = self._apply()
        for todo in self._todos(steps[0]):
            todo.sudo()._action_done()
        self.env.invalidate_all()
        self.assertEqual(steps[0].stage_id.step_state, 'doing')
        self.assertIn('Sign', self.project.next_summary, '由下一步提示確認')

    def test_waiting_stage_is_kept(self):
        """使用者先把下一步改成等機關：輪到時補建待辦，但不改回進行中。"""
        steps = self._apply()
        waiting = self.project.type_ids.filtered(lambda s: s.step_state == 'wait_third')
        steps[1].stage_id = waiting
        self.assertTrue(steps[1].step_started)
        self.assertFalse(self._todos(steps[1]), '改階段不建立待辦')
        self._finish(steps[0])
        self.assertEqual(steps[1].stage_id, waiting)
        self.assertEqual(self._counts(steps), [0, 3, 0, 0])

    def test_portal_collaborator_moves_a_step(self):
        """入口網站協作者把任務搬到「進行中」：照常成功，而且算已開始。"""
        steps = self._apply(todo_mode='none')
        portal = new_test_user(self.env, login='step_portal', email='step_portal@example.com', groups='base.group_portal')
        self.project.privacy_visibility = 'portal'
        self.env['project.share.wizard'].create({
            'res_model': 'project.project', 'res_id': self.project.id,
            'collaborator_ids': [Command.create({'partner_id': portal.partner_id.id, 'access_mode': 'edit'})],
        }).action_share_record()
        self.env.invalidate_all()
        step = steps[1]
        self.assertFalse(step.step_started)
        doing = self.project.type_ids.filtered(lambda s: s.step_state == 'doing')
        step.with_user(portal).write({'stage_id': doing.id})
        self.env.invalidate_all()
        self.assertEqual(step.stage_id, doing)
        self.assertTrue(step.sudo().step_started)
        self.assertFalse(self._todos(step), '改階段不建立待辦')
        with self.assertRaises(AccessError):
            step.with_user(portal).write({'step_started': False})

    def test_subtask_done_does_not_advance(self):
        steps = self._apply()
        child = self.env['project.task'].with_user(self.helper).create(
            {'name': 'Child', 'parent_id': steps[0].id, 'project_id': self.project.id})
        child.action_step_done()
        self.assertEqual(child.state, '1_done')
        self.assertFalse(steps[1].step_started)
        self.assertEqual(steps[0].stage_id.step_state, 'doing')
        self.assertFalse(steps[0]._is_step_done(), '子任務全部完成，步驟仍要由人確認（甘特圖會自動完成上層）')

    def test_plain_task_unchanged(self):
        """沒有用步驟的任務：改階段、完成都不受影響。"""
        project = self.env['project.project'].create({'name': 'Plain'})
        a, b = self.env['project.task.type'].create([
            {'name': 'A', 'project_ids': [Command.link(project.id)]},
            {'name': 'B', 'project_ids': [Command.link(project.id)]}])
        task = self.env['project.task'].create({'name': 'T', 'project_id': project.id, 'stage_id': a.id})
        task.stage_id = b
        self.assertFalse(task.step_started or task.activity_plan_id or task.todo_applied)
        task.state = '1_done'
        self.assertEqual(task.stage_id, b)

    def test_native_button_prefers_task_plan(self):
        steps = self._apply()
        action = steps[1].action_dobtor_apply_activity_plan()
        self.assertEqual(action['context']['default_plan_id'], self.plans[1].id)

    # ===== 4.6 存成範本後再套用 =====

    def test_saved_template_can_be_applied(self):
        steps = self._apply()
        manager = new_test_user(self.env, login='step_manager', email='step_manager@example.com', tz='Asia/Taipei',
                                groups='base.group_user,project.group_project_manager')
        self._step_wizard(steps[1]).action_apply()
        steps.sudo().activity_plan_id = False
        saved = self.env['dobtor.project.template'].browse(
            self.project.with_user(manager).action_save_as_template()['res_id'])
        self.assertNotEqual(saved.line_ids.plan_id, self.plans)
        self.assertEqual(saved.line_ids.mapped('todo_count'), [2, 3, 0, 0])
        other = self._project('Reuse')
        result = self._apply(other, template_id=saved.id)
        self.assertEqual(result.mapped('name'), steps.mapped('name'))
        self.assertEqual(result.mapped(lambda t: self._local(t._step_due())),
                         steps.mapped(lambda t: self._local(t._step_due())))
        self.assertEqual(self._counts(result), [2, 0, 0, 0])
        self.assertEqual([t.user_id for t in self._todos(result[0])], [self.boss, self.helper])

    # ===== 工期（有裝甘特圖） =====

    def _days(self, task):
        """步驟從開始日到完成日有幾個工作天。"""
        start, end = (fields.Datetime.context_timestamp(
            task.with_context(tz='Asia/Taipei'), task[name]).date() for name in ('date_start', 'date_end'))
        return task.project_id._workday_diff(start, end) + 1

    def test_postponed_steps_keep_their_days(self):
        """前一步延期，後面的步驟往後推，但天數不變（以前會變成一天）。"""
        if not self.has_gantt:
            self.skipTest('dobtor_project is not installed')
        steps = self._apply()
        self.assertEqual([self._days(step) for step in steps], [1, 10, 2, 1])
        starts = steps.mapped('date_start')
        steps[0].write({'date_end': self.project._step_datetime(date(2027, 1, 15), 18)})
        self.env.invalidate_all()
        self.assertEqual([self._days(step) for step in steps][1:], [10, 2, 1])
        self.assertTrue(all(step.date_start > start for step, start in zip(steps[1:], starts[1:])))
        # 人改過的天數，下次被推遲也要保留
        steps[2].write({'date_end': steps[2].date_end + timedelta(days=7)})
        days = self._days(steps[2])
        self.assertGreater(days, 2)
        steps[0].write({'date_end': self.project._step_datetime(date(2027, 2, 12), 18)})
        self.env.invalidate_all()
        self.assertEqual([self._days(step) for step in steps][1:], [10, days, 1])

    def test_dragging_does_not_change_the_days(self):
        if not self.has_gantt:
            self.skipTest('dobtor_project is not installed')
        step = self._apply()[1]
        for _index in range(3):
            hours = step.plan_duration
            step.action_move_and_cascade({
                'date_start': fields.Datetime.to_string(step.date_start + timedelta(days=1, hours=3)),
                'date_end': fields.Datetime.to_string(step.date_end + timedelta(days=1, hours=3))})
            self.assertEqual(step.plan_duration, hours)

    def test_plain_tasks_are_not_touched(self):
        if not self.has_gantt:
            self.skipTest('dobtor_project is not installed')
        project = self.env['project.project'].create({'name': 'Plain', 'schedule_start': '2026-12-21 01:00:00'})
        task = self.env['project.task'].create({'name': 'T', 'project_id': project.id, 'plan_duration': 8.0,
                                                'date_start': '2026-12-21 01:00:00', 'date_end': '2026-12-21 09:00:00'})
        task.date_end = '2026-12-24 09:00:00'
        self.assertEqual(task.plan_duration, 8.0, '沒有使用步驟流程的任務維持原行為')
