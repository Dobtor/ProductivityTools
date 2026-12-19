# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

import pytz
from freezegun import freeze_time
from lxml import etree

from odoo import Command, api, fields
from odoo.exceptions import ValidationError
from odoo.modules.registry import Registry
from odoo.tests.common import BaseCase, TransactionCase, get_db_name, new_test_user, tagged

# 台灣 2030-05-15（三）10:00；UTC 還是同一天
NOW = '2030-05-15 02:00:00'


class ProgressCase(TransactionCase):
    """以一般專案使用者操作待辦與任務；專案、階段由系統建立。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))
        freezer = freeze_time(NOW)
        freezer.start()
        cls.addClassCleanup(freezer.stop)
        cls.env.company.write({'dobtor_stall_days': 7, 'dobtor_due_soon_days': 3})
        cls.user, cls.other_user = (
            new_test_user(cls.env, login, groups='base.group_user,project.group_project_user',
                          email='%s@example.com' % login, tz='Asia/Taipei', lang='en_US')
            for login in ('progress_user', 'progress_other'))
        # 把待辦直接掛在專案上需要專案的寫入權，一般專案使用者沒有；比照承辦人員另外給，仍不是管理員
        group = cls.env['res.groups'].create({'name': 'Project editors', 'users': [Command.link(cls.user.id)]})
        cls.env['ir.model.access'].create({
            'name': 'project editors', 'model_id': cls.env['ir.model']._get_id('project.project'),
            'group_id': group.id, 'perm_read': True, 'perm_write': True})
        Stage = cls.env['project.task.type']
        cls.stages = {state: Stage.create({'name': 'S %s' % state, 'sequence': index, 'step_state': state})
                      for index, state in enumerate(('todo', 'doing', 'wait_customer', 'wait_third', 'done'))}
        cls.plain_stage = Stage.create({'name': 'Plain'})
        PStage = cls.env['project.project.stage']
        cls.running = PStage.create({'name': 'R', 'progress_state': 'running'})
        cls.paused = PStage.create({'name': 'P', 'progress_state': 'paused', 'fold': True})
        cls.closed = PStage.create({'name': 'C', 'progress_state': 'closed'})
        cls.project = cls._project('Case')
        cls.today = fields.Date.to_date('2030-05-15')

    @classmethod
    def _project(cls, name, **vals):
        return cls.env['project.project'].create({
            'name': name, 'user_id': cls.user.id, 'stage_id': cls.running.id, 'privacy_visibility': 'employees',
            'type_ids': [Command.set([stage.id for stage in cls.stages.values()])], **vals})

    def _day(self, days):
        return self.today + timedelta(days=days)

    def _due(self, days, hour=18):
        """台灣時間第幾天幾點，換成 UTC。"""
        local = pytz.timezone('Asia/Taipei').localize(datetime.combine(self._day(days), time(hour)))
        return local.astimezone(pytz.utc).replace(tzinfo=None)

    def _set_due(self, step, due):
        if step._step_due_field() == 'date_end':
            step.write({'date_start': due and due - timedelta(hours=8), 'date_end': due, 'date_deadline': due})
        else:
            step.date_deadline = due

    def _step(self, name, days=None, state='todo', project=None, **vals):
        task = self.env['project.task'].with_user(self.user).create({
            'name': name, 'project_id': (project or self.project).id, 'stage_id': self.stages[state].id,
            'user_ids': [Command.set(self.user.ids)], **vals})
        self._set_due(task, self._due(days) if days is not None else False)
        return task

    def _todo(self, summary, days=0, record=None, **vals):
        record = self.project if record is None else record
        target = {'res_model_id': self.env['ir.model']._get_id(record._name), 'res_id': record.id} if record else {}
        return self.env['mail.activity'].with_user(self.user).create({
            'summary': summary, 'user_id': self.user.id, 'date_deadline': self._day(days), **target, **vals})

    def _finish(self, activity):
        self.env['mail.activity.done.wizard'].with_user(self.user).create({'activity_id': activity.id}).action_done()

    def _set_moved(self, days, project=None):
        project = project or self.project
        project._progress_store({'last_movement_date': 'date'},
                                {project.id: {'last_movement_date': self._day(-days)}})


@tagged('post_install', '-at_install')
class TestProgress(ProgressCase):

    def test_next_is_earliest_open_todo(self):
        step = self._step('Contract', 5)
        child = self._step('Copy', 5, parent_id=step.id)
        late = self._todo('Late', 4)
        tie = self._todo('Tie', 2, record=child, user_id=self.other_user.id)
        second = self._todo('Second with the same date', 2, record=step)
        self.assertEqual(self.project.next_activity_id, tie, '同日取編號較小者；子任務上的待辦也算')
        self.assertEqual((self.project.next_summary, self.project.next_user_id, self.project.next_date),
                         ('Tie', self.other_user, self._day(2)))
        self._finish(tie)
        self.assertEqual(self.project.next_summary, 'Second with the same date')
        self._finish(second)
        self.assertEqual(self.project.next_activity_id, late)

    def test_next_step_without_todo(self):
        self.assertFalse(self.project.next_summary, '沒有步驟也沒有待辦時留空')
        self._step('Second', 6)
        first = self._step('First', 3, user_ids=[Command.set(self.other_user.ids)])
        self._step('No date')
        self.assertFalse(self.project.next_activity_id)
        self.assertEqual(self.project.next_summary, 'Confirm the step is complete: First')
        self.assertEqual((self.project.next_user_id, self.project.next_date), (self.other_user, self._day(3)))
        first.user_ids = False
        self.assertEqual(self.project.next_user_id, self.user, '步驟沒有負責人時用專案負責人')

    def test_step_date_uses_local_day(self):
        """台灣 5/16 07:00 = UTC 5/15 23:00，不可顯示成 5/15。"""
        step = self._step('Early', 1)
        self._set_due(step, datetime(2030, 5, 15, 23))
        self.assertEqual(self.project.next_date, self._day(1))

    def test_native_date_end_is_not_the_due_date(self):
        """沒裝甘特圖時 date_end 是結案時間：不可用來排序、顯示到期或判斷逾期。"""
        if 'date_start' in self.env['project.task']._fields:
            self.assertEqual(self.env['project.task']._step_due_field(), 'date_end')
            self.skipTest('The gantt is installed: date_end is the planned end')
        self.assertEqual(self.env['project.task']._step_due_field(), 'date_deadline')
        first = self._step('First', 5)
        second = self._step('Second', 6)
        second.date_end = self._due(-9)
        self.assertEqual(self.project._step_tasks(), first | second)
        self.assertEqual(self.project.next_date, self._day(5))
        first.date_end = self._due(-9)
        self.assertEqual(self.project.next_date, self._day(5))
        self.assertFalse(self.project.attention)
        first.date_deadline = self._due(-1)
        self.assertEqual(self.project.attention, 'overdue')

    def test_step_order_and_counts(self):
        third = self._step('Third')
        second = self._step('Second', 3, sequence=20)
        first = self._step('First', 3, sequence=10)
        child = self._step('Child', 1, parent_id=first.id)
        self.assertEqual(self.project._step_tasks().ids, [first.id, second.id, third.id], '只有第一層；沒有日期的排最後')
        self.assertNotIn(child, self.project._open_steps())
        self.assertEqual(self.project.step_progress, '0 / 3')
        first.stage_id = self.stages['done']
        second.state = '1_done'
        self.assertTrue(first._is_step_done() and second._is_step_done())
        self.assertFalse(third._is_step_done())
        self.assertEqual(self.project._current_step(), third)
        self.assertEqual(self.project.step_progress, '2 / 3')
        self.assertFalse(self._project('Empty').step_progress)

    def test_waiting_for(self):
        step = self._step('A', 1)
        self._step('B', 2, state='wait_third')
        for state, expected in (('todo', 'internal'), ('doing', 'internal'), ('wait_customer', 'customer'),
                                ('wait_third', 'third_party')):
            step.stage_id = self.stages[state]
            self.assertEqual(self.project.waiting_for, expected)
        self.project.stage_id = self.closed
        self.assertFalse(self.project.waiting_for)

    def test_waiting_for_needs_step_state(self):
        plain = self._project('Plain', type_ids=[Command.set(self.plain_stage.ids)])
        self._step('A', 1, project=plain, stage_id=self.plain_stage.id)
        self.assertEqual(plain.next_date, self._day(1))
        self.assertFalse(plain.waiting_for, '階段都沒設定步驟狀態的專案不受影響')

    def test_attention_overdue(self):
        step = self._step('A', 0)
        self.assertEqual(self.project.attention, 'due_soon', '當天到期不算逾期')
        self._set_due(step, self._due(-1))
        self.assertEqual(self.project.attention, 'overdue', '目前步驟過了預定完成日')
        self._set_due(step, self._due(20))
        self.assertFalse(self.project.attention)
        self._todo('Late', -1)
        self.assertEqual(self.project.attention, 'overdue')

    def test_attention_due_soon_boundary(self):
        todo = self._todo('T', 4)
        self.assertFalse(self.project.attention)
        todo.date_deadline = self._day(3)
        self.assertEqual(self.project.attention, 'due_soon')
        self.env.company.dobtor_due_soon_days = 2
        self.assertFalse(self.project.attention, '改設定後立即重算')
        self.env.company.dobtor_due_soon_days = 0
        todo.date_deadline = self._day(0)
        self.assertEqual(self.project.attention, 'due_soon', '0 天＝只看當天')

    def test_attention_stalled_boundary(self):
        self._set_moved(7)
        self.assertFalse(self.project.attention, '剛好 7 天還不算停滯')
        self._set_moved(8)
        self.assertEqual(self.project.attention, 'stalled')
        self.env.company.dobtor_stall_days = 8
        self.assertFalse(self.project.attention)

    def test_attention_priority(self):
        self._set_moved(30)
        self.project.user_id = False
        todo = self._todo('T', -1)
        self.assertEqual(self.project.attention, 'overdue')
        todo.date_deadline = self._day(1)
        self.assertEqual(self.project.attention, 'unassigned')
        self.project.user_id = self.user
        self.assertEqual(self.project.attention, 'stalled')
        self._set_moved(0)
        self.assertEqual(self.project.attention, 'due_soon')

    def test_paused_and_closed(self):
        todo = self._todo('T', 20)
        self.project.stage_id = self.paused
        self._set_moved(30)
        self.assertFalse(self.project.attention, '暫停不計停滯')
        self.assertEqual(self.project.next_activity_id, todo, '暫停仍顯示下一步')
        todo.date_deadline = self._day(-1)
        self.assertEqual(self.project.attention, 'overdue', '暫停仍列逾期')
        self.project.stage_id = self.closed
        self.assertFalse(self.project.attention)
        self.assertFalse(self.project.next_activity_id or self.project.next_summary)

    def test_fold_means_closed_when_not_set(self):
        self._todo('T', -1)
        stage = self.env['project.project.stage'].create({'name': 'X'})
        self.project.stage_id = stage
        self.assertEqual(self.project.attention, 'overdue')
        stage.fold = True
        self.assertFalse(self.project.attention)
        stage.progress_state = 'running'
        self.assertEqual(self.project.attention, 'overdue', '有設定時以設定為準')

    def test_helpdesk_reports_are_excluded(self):
        if 'is_helpdesk' not in self.env['mail.activity']._fields:
            self.skipTest('dobtor_helpdesk is not installed')
        todo = self._todo('T', 5)
        report = self._todo('Report', 1)
        self.assertEqual(self.project.next_activity_id, report)
        report.sudo().with_context(helpdesk_scope_change=True).write({
            'helpdesk_scope': 'project',
            'activity_type_id': self.env.ref('dobtor_helpdesk.mail_activity_type_report').id})
        self.assertTrue(report.is_helpdesk)
        self.assertEqual(self.project.next_activity_id, todo, '提報不列入下一步')

    def test_summary_does_not_depend_on_who_triggers(self):
        self.env['res.lang']._activate_lang('zh_TW')
        self.user.lang = 'zh_TW'
        self._step('A', 1)
        self.project.with_context(lang='en_US')._refresh_progress()
        by_english = self.project.next_summary
        self.project.with_context(lang='zh_TW')._refresh_progress()
        self.assertEqual(self.project.next_summary, by_english)

    def test_stored_without_touching_the_project(self):
        self.env.flush_all()
        self.env.cr.execute("UPDATE project_project SET write_date = '2020-01-01' WHERE id = %s", self.project.ids)
        self.project.invalidate_recordset()
        messages = self.project.message_ids
        self._todo('T', 1)
        self.env.flush_all()
        self.env.cr.execute('SELECT next_summary, write_date FROM project_project WHERE id = %s', self.project.ids)
        self.assertEqual(self.env.cr.fetchone(), ('T', datetime(2020, 1, 1)), '沒有人編輯過專案，write_date 不變')
        self.assertEqual(self.project.message_ids, messages)
        self.assertEqual(self.env['project.project'].search([('next_summary', '=', 'T')]), self.project)

    def test_unchanged_values_are_not_written(self):
        self._todo('T', 1)
        self.env.flush_all()

        def version():  # PostgreSQL 每次 UPDATE 都會換 ctid，即使值相同
            self.env.cr.execute('SELECT ctid::text FROM project_project WHERE id = %s', self.project.ids)
            return self.env.cr.fetchone()
        before = version()
        self._todo('Later', 5)
        self.project._refresh_progress()
        self.env.flush_all()
        self.assertEqual(version(), before)
        self._todo('Earlier', 0)
        self.env.flush_all()
        self.assertNotEqual(version(), before)

    def test_setting_limits(self):
        for vals in ({'dobtor_stall_days': 0}, {'dobtor_due_soon_days': -1}):
            with self.assertRaises(ValidationError):
                self.env.company.write(vals)
        self.env.company.write({'dobtor_stall_days': 7, 'dobtor_due_soon_days': 3})
        self.env['res.config.settings'].create({'dobtor_due_soon_days': 0}).execute()
        self.assertEqual(self.env.company.dobtor_due_soon_days, 0, '0 要存得住')

    def test_project_list_is_unchanged_by_default(self):
        arch = etree.fromstring(self.env['project.project'].get_view(
            self.env.ref('project.view_project').id, 'list')['arch'])
        for name in ('next_summary', 'next_user_id', 'next_date', 'waiting_for', 'attention', 'step_progress'):
            self.assertEqual(arch.xpath("//field[@name='%s']/@optional" % name), ['hide'])

    def test_group_by_attention_order(self):
        self._todo('T', 1)
        late = self._project('Late')
        self._todo('L', -1, record=late)
        groups = self.env['project.project'].web_read_group(
            [('id', 'in', (self.project | late).ids)], ['__count'], ['attention'])['groups']
        self.assertEqual([group['attention'] for group in groups], ['overdue', 'due_soon'])


@tagged('post_install', '-at_install')
class TestProgressTriggers(ProgressCase):
    """每個會改變下一步的動作各一項；先確認改之前的值，確保測試真的會失敗。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.second = cls._project('Second case')

    def _next(self, project=None):
        """回到資料庫重讀，等同使用者重新整理。"""
        project = project or self.project
        self.env.flush_all()
        project.invalidate_recordset()
        return project.next_summary or ''

    # ===== 待辦 =====

    def test_todo_create_edit_unlink(self):
        self.assertEqual(self._next(), '')
        first = self._todo('First', 2)
        self.assertEqual(self._next(), 'First')
        second = self._todo('Second', 1)
        self.assertEqual(self._next(), 'Second')
        second.date_deadline = self._day(3)
        self.assertEqual(self._next(), 'First', '改期')
        first.summary = 'Renamed'
        self.assertEqual(self._next(), 'Renamed')
        first.unlink()
        self.assertEqual(self._next(), 'Second', '刪除')

    def test_todo_reassign(self):
        todo = self._todo('T', 1)
        self.assertEqual(self.project.next_user_id, self.user)
        self.env['mail.activity.reassign.wizard'].with_user(self.user).with_context(
            default_activity_id=todo.id).create({'new_user_id': self.other_user.id, 'reason': 'x'}).action_confirm()
        self._next()
        self.assertFalse(todo.active, '變更指派＝建立新待辦並取消原待辦')
        self.assertNotEqual(self.project.next_activity_id, todo)
        self.assertEqual(self.project.next_user_id, self.other_user)
        self.project.next_activity_id.sudo().user_id = self.user  # 領取、會議中改派：直接改負責人
        self._next()
        self.assertEqual(self.project.next_user_id, self.user)

    def test_todo_done_cancel_restore(self):
        self._todo('Later', 5)
        done, cancelled = self._todo('Done', 1), self._todo('Cancelled', 2)
        self.assertEqual(self._next(), 'Done')
        self._finish(done)
        self.assertEqual(self._next(), 'Cancelled')
        self.env['mail.activity.cancel.wizard'].with_user(self.user).create({
            'activity_id': cancelled.id, 'reason': 'x'}).action_cancel_activity()
        self.assertEqual(self._next(), 'Later')
        cancelled.action_restore()
        self.assertEqual(self._next(), 'Cancelled')
        done.action_restore()
        self.assertEqual(self._next(), 'Done')

    def test_todo_postpone_and_replan(self):
        todo = self._todo('T', 1, planned_date=self._day(1))
        self._todo('Other', 2)
        self.env['mail.activity.postpone.wizard'].with_user(self.user).with_context(
            default_activity_id=todo.id).create({'reason': 'x'}).action_postpone()
        self.assertFalse(todo.planned_date)
        self.assertEqual(self._next(), 'T', '延期只清空計畫日，到期日不變')
        todo.planned_date = self._day(4)
        self.assertEqual(todo.date_deadline, self._day(4), '計畫日晚於到期日時，到期日順延')
        self.assertEqual(self._next(), 'Other')

    def test_todo_merge_unmerge(self):
        master, source = self._todo('Master', 5), self._todo('Source', 1)
        self.assertEqual(self._next(), 'Source')
        source.action_merge(master)
        self.assertEqual((self._next(), self.project.next_date), ('Master', self._day(1)), '併入後取較早的到期日')
        source.action_unmerge()
        master.date_deadline = self._day(5)
        self.assertEqual(self._next(), 'Source')

    def test_todo_moves_to_another_project(self):
        mine, theirs = self._step('Mine', 9), self._step('Theirs', 9, project=self.second)
        todo = self._todo('T', 1, record=mine)
        self.assertEqual((self._next(), self._next(self.second)),
                         ('T', 'Confirm the step is complete: Theirs'))
        todo.write({'res_id': theirs.id})
        self.assertEqual((self._next(), self._next(self.second)),
                         ('Confirm the step is complete: Mine', 'T'), '新舊兩個專案都要更新')
        free = self._todo('Free', 0, record=False, project_id=self.project.id)
        self.assertFalse(free.res_model)
        self.assertEqual(self._next(), 'Free', '沒掛文件的待辦看專案欄位')
        free.project_id = self.second
        self.assertEqual((self._next(), self._next(self.second)), ('Confirm the step is complete: Mine', 'Free'))

    def test_todo_on_task_belongs_to_the_tasks_project(self):
        todo = self._todo('T', 1, record=self._step('Mine', 9))
        if not todo._project_fill_empty():  # 行業模組可以選擇一律填上
            self.assertFalse(todo.project_id, '專案欄位空白也要歸到任務的專案')
        self.assertEqual(self._next(), 'T')
        todo.project_id = self.second
        self.assertEqual((self._next(), self._next(self.second)), ('T', ''), '任務的專案優先')

    def test_many_changes_are_computed_once(self):
        self.env.flush_all()
        calls = []
        Project = type(self.env['project.project'])
        origin = Project._progress_values

        def values(records):
            calls.append(len(records))
            return origin(records)
        self.patch(Project, '_progress_values', values)
        todos = [self._todo('T%s' % index, index) for index in range(1, 11)]
        todos += [self._todo('S%s' % index, index, record=self.second) for index in range(1, 11)]
        for todo in todos[::2]:
            todo.summary = 'x'
        self.env.flush_all()
        self.assertEqual(calls, [2], '同一交易多次變更，兩個專案合起來只算一次')

    # ===== 任務 =====

    def test_task_create_date_state_stage(self):
        first = self._step('First', 1)
        self._step('Second', 2, state='wait_customer')
        self.assertTrue(self._next().endswith('First'))
        self._set_due(first, self._due(3))
        self.assertTrue(self._next().endswith('Second'), '改預定完成日')
        self.assertEqual(self.project.waiting_for, 'customer')
        self._set_due(first, self._due(1))
        first.state = '1_done'
        self.assertTrue(self._next().endswith('Second'), '改狀態')
        first.state = '01_in_progress'
        self.assertTrue(self._next().endswith('First'))
        first.stage_id = self.stages['done']
        self.assertTrue(self._next().endswith('Second'), '改階段')

    def test_task_project_parent_archive_unlink(self):
        first, second = self._step('First', 1), self._step('Second', 2)
        self._todo('On second', 0, record=second)
        self.assertEqual(self._next(), 'On second')
        second.project_id = self.second
        self.assertEqual((self._next(), self._next(self.second)),
                         ('Confirm the step is complete: First', 'On second'), '任務換專案，待辦跟著走')
        third = self._step('Third', 3)
        first.parent_id = third
        self.assertTrue(self._next().endswith('Third'), '變成子任務後不再是步驟')
        third.active = False
        self.assertFalse(self._next().endswith('Third'), '封存')
        second.sudo().unlink()
        self.assertEqual(self._next(self.second), '', '刪除任務時待辦一起消失')

    def test_task_stage_meaning_changes(self):
        self._step('A', 1, state='wait_customer')
        self._next()
        self.assertEqual(self.project.waiting_for, 'customer')
        self.stages['wait_customer'].step_state = 'wait_third'
        self._next()
        self.assertEqual(self.project.waiting_for, 'third_party')

    # ===== 專案 =====

    def test_project_manager_stage_archive(self):
        self._todo('T', 1)
        self._next()
        self.assertEqual(self.project.attention, 'due_soon')
        self.project.user_id = False
        self._next()
        self.assertEqual(self.project.attention, 'unassigned')
        self.project.stage_id = self.closed
        self.assertEqual(self._next(), '')
        self.closed.progress_state = 'running'
        self.assertEqual(self._next(), 'T', '專案階段的設定改變')
        self._step('A', 1)
        self.project.active = False
        self.assertEqual(self._next(), '')
        self.project.active = True
        self.assertEqual(self._next(), 'Confirm the step is complete: A', '封存時原生會刪除專案上的待辦')

    # ===== 動靜 =====

    def _moved(self):
        self._next()
        return self.project.last_movement_date

    def test_movement(self):
        step = self._step('A', 20)
        child = self._step('A.1', 20, parent_id=step.id)
        todo = self._todo('T', 20)
        report = {'progress_date': fields.Datetime.now()} if 'progress_date' in step._fields else None
        actions = [
            lambda: self._finish(todo),
            lambda: step.write({'stage_id': self.stages['doing'].id}),
            lambda: child.write({'state': '03_approved'}),
            lambda: self.env['project.update'].create(
                {'project_id': self.project.id, 'name': 'U', 'status': 'on_track'}),
            lambda: self.project.write({'stage_id': self.paused.id}),
        ] + ([lambda: step.write(report)] if report else [])
        for index, action in enumerate(actions):
            self._set_moved(30)
            self.assertEqual(self._moved(), self._day(-30))
            action()
            self.assertEqual(self._moved(), self.today, '動作 %s' % index)

    def test_not_movement(self):
        step = self._step('A', 20)
        self._set_moved(30)
        todo = self._todo('T', 20)
        todo.date_deadline = self._day(21)
        todo._action_cancel(feedback='x')
        step.write({'name': 'B', 'stage_id': step.stage_id.id})
        self.assertEqual(self._moved(), self._day(-30), '新增、改期、取消待辦與沒有真的換階段都不算')
        self.assertEqual(self.project.attention, 'stalled')

    def test_movement_baseline_for_existing_projects(self):
        step = self._step('A', 20)
        todo = self._todo('T', 20, record=step)
        self._finish(todo)
        self.env.flush_all()
        cr = self.env.cr
        cr.execute("UPDATE project_project SET create_date = '2030-01-01', last_movement_date = NULL WHERE id = %s",
                   self.project.ids)
        cr.execute("UPDATE project_task SET date_last_stage_update = '2030-02-01' WHERE id = %s", step.ids)
        cr.execute("UPDATE mail_activity SET done_date = '2030-03-01 20:00:00' WHERE id = %s", todo.ids)
        self.env.invalidate_all()
        self.env.add_to_compute(self.project._fields['last_movement_date'], self.project)
        self.assertEqual(self.project.last_movement_date, fields.Date.to_date('2030-03-02'), '最近一次，以台灣日期計')

    def test_untouched_new_project_becomes_stalled(self):
        """建立後完全沒人動的專案：以建立日當作最後動靜，超過停滯天數就要列出來。"""
        project = self._project('Untouched')
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(project.last_movement_date, self.today)
        self.assertFalse(project.attention)
        for moment, attention in (('2030-05-21 21:30:00', False), ('2030-05-22 21:30:00', 'stalled')):  # 第 7、8 天
            with freeze_time(moment):
                self.env['project.project']._cron_refresh_progress()
            self.env.invalidate_all()
            self.assertEqual(project.attention, attention, moment)

    # ===== 每日排程 =====

    def test_cron(self):
        cron = self.env.ref('dobtor_mail_activity_project.ir_cron_refresh_project_progress')
        self.assertEqual(cron.nextcall.strftime('%H:%M'), '21:30', '05:30（台灣）')
        self._todo('T', 0)
        paused, closed, folded = (self._project(name) for name in ('Paused', 'Closed', 'Folded'))
        paused.stage_id, closed.stage_id = self.paused, self.closed
        folded.stage_id = self.env['project.project.stage'].create({'name': 'F', 'fold': True})
        self._next()
        self.assertEqual(self.project.attention, 'due_soon')
        refreshed = []
        Project = type(self.env['project.project'])
        origin = Project._refresh_progress

        def refresh(records):
            refreshed.extend(records.ids)
            return origin(records)
        self.patch(Project, '_refresh_progress', refresh)
        with freeze_time('2030-05-15 21:30:00'):  # 台灣 5/16 05:30，UTC 仍是 5/15
            self._next()
            self.assertEqual(self.project.attention, 'due_soon', '排程執行前還是昨天的值')
            self.env['project.project']._cron_refresh_progress(batch_size=1)
        self._next()
        self.assertEqual(self.project.attention, 'overdue')
        self.assertTrue({self.project.id, self.second.id, paused.id} <= set(refreshed))
        self.assertFalse({closed.id, folded.id} & set(refreshed), '只處理未結案專案')


@tagged('post_install', '-at_install')
class TestProjectFollowsDocument(ProgressCase):
    """待辦掛在任務或專案上時，專案欄位以文件為準；依專案分組、下一步與權限才會一致。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.second = cls._project('Second case')

    def _check(self, todo, project):
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(todo.project_id, project)
        other = (self.project | self.second) - project
        self.assertEqual((project.next_activity_id, other.next_activity_id), (todo, todo.browse()))

    def test_task_moves_with_subtasks(self):
        step = self._step('A', 5)
        child = self._step('A.1', 5, parent_id=step.id)
        grandchild = self._step('A.1.1', 5, parent_id=child.id)
        todo = self._todo('T', 1, record=grandchild, project_id=self.project.id)
        done = self._todo('Done', 1, record=step, project_id=self.project.id)
        untagged = self._todo('Untagged', 3, record=step)
        kept_empty = not untagged.project_id
        cancelled = self._todo('Cancelled', 1, record=step, project_id=self.project.id)
        self._finish(done)
        cancelled._action_cancel(feedback='x')
        self._check(todo, self.project)
        step.project_id = self.second
        self.assertEqual(grandchild.project_id, self.second, '前提：子任務跟著走')
        self._check(todo, self.second)
        self.assertEqual(done.project_id, self.project, '已完成的是歷史，不動')
        self.assertEqual(cancelled.project_id, self.project, '已取消的也不動')
        done.action_restore()
        self.assertEqual(done.project_id, self.second, '還原後又是未完成的，跟任務一致')
        if kept_empty:
            self.assertFalse(untagged.project_id, '原本沒填專案的不主動補')

    def test_task_becomes_private(self):
        step = self._step('A', 5)
        todo = self._todo('T', 1, record=step, project_id=self.project.id)
        step.sudo().write({'project_id': False})
        self.env.flush_all()
        self.assertFalse(todo.project_id)
        self.assertFalse(self.project.next_activity_id)

    def test_transfer(self):
        step, target = self._step('A', 5), self._step('B', 5, project=self.second)
        todo = self._todo('T', 1, record=step, project_id=self.project.id)
        self.env['mail.activity.transfer.wizard'].with_user(self.user).with_context(
            default_activity_id=todo.id).create({'target_ref': 'project.task,%s' % target.id}).action_transfer()
        self._check(todo, self.second)
        todo.target_ref = 'project.task,%s' % step.id
        self._check(todo, self.project)
        partner = self.env['res.partner'].create({'name': 'X'})
        todo.write({'res_model_id': self.env['ir.model']._get_id('res.partner'), 'res_id': partner.id})
        self.env.flush_all()
        self.assertFalse(todo.project_id, '專案是由原本的文件帶來的，移走後不留著')
        self.assertFalse(self.project.next_activity_id)

    def test_own_project_is_kept_on_other_documents(self):
        """沒有專案的文件：使用者自己填的專案保留。"""
        partner = self.env['res.partner'].create({'name': 'X'})
        todo = self._todo('T', 1, record=False, project_id=self.project.id)
        todo.write({'res_model_id': self.env['ir.model']._get_id('res.partner'), 'res_id': partner.id})
        self._check(todo, self.project)
        todo.project_id = self.second
        self._check(todo, self.second)

    def test_mismatch_is_corrected(self):
        """直接改成別的專案，或建立時就不一致：以文件為準。"""
        step = self._step('A', 5)
        todo = self._todo('T', 1, record=step, project_id=self.second.id)
        self._check(todo, self.project)
        todo.project_id = self.second
        self._check(todo, self.project)

    def test_cron_skips_only_the_broken_project(self):
        """一個專案算不出來（任何錯誤），同一批與後面的專案照常更新。"""
        self._todo('T', 0)
        self._todo('S', 0, record=self.second)
        self.env.flush_all()
        Project = type(self.env['project.project'])
        origin = Project._progress_values

        def values(records):
            if self.project in records:
                raise ValueError('broken data')
            return origin(records)
        self.patch(Project, '_progress_values', values)
        with freeze_time('2030-05-15 21:30:00'), self.assertLogs(
                'odoo.addons.dobtor_mail_activity_project.models.project_progress', 'ERROR') as logs:
            self.env['project.project']._cron_refresh_progress()
        self.env.invalidate_all()
        self.assertEqual(self.second.attention, 'overdue')
        self.assertEqual(len(logs.output), 1)
        self.assertIn(str(self.project.id), logs.output[0])


@tagged('post_install', '-at_install')
class TestProgressConcurrency(BaseCase):
    """兩個真實連線同時操作同一個專案。資料要真的提交才看得到彼此，所以不用 TransactionCase，結束後自己清掉。"""

    def setUp(self):
        super().setUp()
        self.registry = Registry(get_db_name())
        # 測試時預設直接寫入；這裡要測的是正式環境的做法
        self.patch(self.registry['project.project'], '_progress_write_now',
                   lambda records: bool(records.env.context.get('progress_write_now')))

        def create(env):
            project = env['project.project'].create({'name': 'Concurrent', 'user_id': env.uid})
            self.addCleanup(self._run, lambda env: env['project.project'].browse(project.id).exists().unlink())
            today = fields.Date.today()
            todos = env['mail.activity']._create_each([{
                'summary': name, 'user_id': env.uid, 'date_deadline': today + timedelta(days=days),
                'res_model_id': env['ir.model']._get_id('project.project'), 'res_id': project.id,
            } for days, name in enumerate('ABC', start=5)])
            return project.id, todos.ids
        self.project_id, self.todo_ids = self._run(create)
        # 昨天的動靜，今天完成待辦才會需要寫入
        self._run(lambda env: env.cr.execute(
            'UPDATE project_project SET last_movement_date = last_movement_date - 1 WHERE id = %s', [self.project_id]))

    def _env(self, cr):
        cr.execute("SET lock_timeout = '2s'")  # 有問題時要失敗，不要卡住
        return api.Environment(cr, 2, {'tracking_disable': True})

    def _run(self, function):
        with self.registry.cursor() as cr:
            return function(self._env(cr))

    def _done(self, env, index):
        env['mail.activity'].browse(self.todo_ids[index]).write({
            'active': False, 'done_date': fields.Datetime.now()})
        env.flush_all()

    def _stored(self):
        def read(env):
            project = env['project.project'].browse(self.project_id)
            return project.next_summary, project.last_movement_date == project._progress_local_date()
        return self._run(read)

    def test_two_people_finish_todos(self):
        with self.registry.cursor() as cr1, self.registry.cursor() as cr2:
            env1, env2 = self._env(cr1), self._env(cr2)
            for env in (env1, env2):  # 兩人都在對方提交之前就開始
                env['mail.activity'].browse(self.todo_ids).mapped('summary')
            self._done(env1, 0)
            self._done(env2, 1)  # 不等第一人、不出錯
            self.assertEqual(env1['project.project'].browse(self.project_id).next_summary, 'B', '同一請求讀到新值')
            self.assertEqual(env2['project.project'].browse(self.project_id).next_summary, 'A')
        self.assertEqual(self._stored(), ('C', True), '不可停在已完成的 A 或 B')

    def test_finish_todo_while_project_is_edited(self):
        with self.registry.cursor() as cr1, self.registry.cursor() as cr2:
            env1, env2 = self._env(cr1), self._env(cr2)
            self._done(env1, 0)
            env2['project.project'].browse(self.project_id).name = 'Renamed'
            env2.flush_all()  # 完成待辦的人還沒提交，改專案的人不用等
            cr2.commit()
        self.assertEqual(self._stored(), ('B', True))

    def test_locked_project_is_left_to_the_cron(self):
        """有人長時間佔用專案：完成待辦照樣成功，稍後由排程補算。"""
        def triggers(env):
            cron = env.ref('dobtor_mail_activity_project.ir_cron_refresh_project_progress')
            return env['ir.cron.trigger'].search([('cron_id', '=', cron.id)])
        before = self._run(lambda env: triggers(env).ids)
        self.addCleanup(self._run, lambda env: triggers(env).filtered(lambda t: t.id not in before).unlink())
        with self.registry.cursor() as cr1:
            env1 = self._env(cr1)  # 要留住：交易只以弱參照記錄 env，被回收就沒有東西可寫，也就沒有鎖
            env1['project.project'].browse(self.project_id).name = 'Long edit'
            env1.flush_all()
            self._run(lambda env: self._done(env, 0))
        self.assertFalse(self._run(lambda env: env['mail.activity'].browse(self.todo_ids[0]).active))
        self.assertEqual(len(self._run(lambda env: triggers(env).ids)), len(before) + 1)

    def test_rollback_leaves_nothing_behind(self):
        with self.registry.cursor() as cr:
            self._done(self._env(cr), 0)
            cr.rollback()
            self.assertFalse(cr.postcommit.data)
        self.assertEqual(self._stored(), ('A', False))
