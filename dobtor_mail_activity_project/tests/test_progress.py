# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

import pytz
from freezegun import freeze_time
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged

# 台灣 2030-05-15（三）10:00；UTC 還是同一天
NOW = '2030-05-15 02:00:00'


class ProgressCase(TransactionCase):
    """以一般專案使用者操作待辦與任務；專案、階段由系統建立。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        freezer = freeze_time(NOW)
        freezer.start()
        cls.addClassCleanup(freezer.stop)
        cls.env.company.write({'dobtor_stall_days': 7, 'dobtor_due_soon_days': 3})
        cls.user, cls.other_user = (
            new_test_user(cls.env, login, groups='base.group_user,project.group_project_user',
                          email='%s@example.com' % login, tz='Asia/Taipei')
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
