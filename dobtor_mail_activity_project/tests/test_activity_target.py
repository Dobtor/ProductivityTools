# -*- coding: utf-8 -*-

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests.common import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestActivityTarget(TransactionCase):
    """交辦：待辦一定掛在選定的專案或它的任務上。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 比對的是英文原文，固定語言才不受安裝的譯文影響
        cls.env = cls.env(context=dict(cls.env.context, lang='en_US'))

        def user(login, groups='base.group_user,project.group_project_user'):
            return new_test_user(cls.env, login=login, email='%s@example.com' % login, groups=groups)

        cls.staff = user('target_staff')
        cls.owner = user('target_owner')
        cls.worker = user('target_worker')
        cls.manager = user('target_manager', 'base.group_user,project.group_project_manager')
        cls.customer = cls.env['res.partner'].create({'name': 'Target Customer'})
        stage = cls.env['project.task.type'].create({'name': 'Doing', 'step_state': 'doing'})
        cls.done_stage = cls.env['project.task.type'].create({'name': 'Finished', 'step_state': 'done'})
        cls.p1, cls.p2 = cls.env['project.project'].create([{
            'name': name, 'partner_id': cls.customer.id, 'user_id': cls.owner.id,
            'privacy_visibility': 'employees', 'type_ids': [Command.set((stage | cls.done_stage).ids)],
        } for name in ('Case A', 'Case B')])

        def task(name, project, **kw):
            return cls.env['project.task'].create({
                'name': name, 'project_id': project.id, 'stage_id': stage.id, 'user_ids': False, **kw})

        cls.a1 = task('A1', cls.p1, sequence=1, stage_id=cls.done_stage.id)
        cls.a2 = task('A2', cls.p1, sequence=2, user_ids=[Command.set(cls.worker.ids)])
        cls.a3 = task('A3', cls.p1, sequence=3)
        cls.b1 = task('B1', cls.p2, sequence=1)
        cls.channel = cls.env['discuss.channel'].with_user(cls.staff).create({
            'name': 'Customer talk', 'channel_type': 'group',
            'channel_member_ids': [Command.create({'partner_id': cls.customer.id})],
        })

    def _message(self):
        return self.channel.message_post(
            body='Please bring the seal certificate', message_type='comment', author_id=self.customer.id
        ).with_user(self.staff)

    def _form(self, action, user=None):
        """依伺服器回傳的動作開視窗，和瀏覽器一樣帶著按鈕的 active_*。"""
        context = {**action['context'], 'active_model': 'project.project', 'active_id': self.p2.id,
                   'active_ids': self.p2.ids}
        view = action['views'][0][0]
        return Form(self.env[action['res_model']].with_user(user or self.staff).with_context(**context),
                    view=view or None)

    def _create(self, form):
        wizard = form.save()
        activity = self.env['mail.activity'].browse(wizard.action_create_todo()['infos']['activity_id'])
        # 必守：待辦所屬任務的專案＝待辦的專案
        if activity.res_model == 'project.task':
            self.assertEqual(self.env['project.task'].browse(activity.res_id).project_id, activity.project_id)
        elif activity.res_model:
            self.assertEqual((activity.res_model, activity.res_id), ('project.project', activity.project_id.id))
        return activity

    # ---------------- 從專案、任務 ----------------
    def test_from_project_uses_current_task(self):
        form = self._form(self.p1.with_user(self.staff).action_delegate_activity())
        self.assertEqual(form.task_id, self.a2, "the first unfinished task")
        self.assertEqual(form.activity_user_id, self.worker)
        self.assertEqual(form.partner_id, self.customer)
        form.summary = 'Do it'
        activity = self._create(form)
        self.assertEqual((activity.res_model, activity.res_id), ('project.task', self.a2.id))
        self.assertEqual(activity.project_id, self.p1)

    def test_changing_project_moves_the_target(self):
        """試作的錯誤：待辦掛到開啟視窗的那個專案的任務。"""
        self.channel.write({'project_ids': [Command.set((self.p1 | self.p2).ids)]})
        form = self._form(self._message().action_create_activity_from_message())
        self.assertEqual((form.project_id, form.task_id), (self.p1, self.a2))
        form.project_id = self.p2
        self.assertEqual(form.task_id, self.b1, "the task follows the project")
        self.assertEqual(form.activity_user_id, self.owner)
        activity = self._create(form)
        self.assertEqual((activity.res_model, activity.res_id), ('project.task', self.b1.id))
        self.assertEqual(activity.project_id, self.p2)

    def test_without_task_goes_to_the_project(self):
        form = self._form(self.p1.with_user(self.manager).action_delegate_activity(), self.manager)
        form.summary = 'General'
        form.task_id = self.env['project.task']
        self.assertEqual(form.activity_user_id, self.owner, "no task: the project manager")
        activity = self._create(form)
        self.assertEqual((activity.res_model, activity.res_id), ('project.project', self.p1.id))
        self.env.invalidate_all()
        self.assertEqual(self.p1.next_activity_id, activity)

    def test_without_task_and_without_write_access(self):
        """一般專案使用者不能改專案：仍可交辦，待辦只記專案，下一步照樣算得到。"""
        self.assertFalse(self.p1.with_user(self.staff).has_access('write'))
        form = self._form(self.p1.with_user(self.staff).action_delegate_activity())
        form.summary = 'General'
        form.task_id = self.env['project.task']
        activity = self._create(form)
        self.assertFalse(activity.res_model)
        self.assertEqual(activity.project_id, self.p1)
        self.env.invalidate_all()
        self.assertEqual(self.p1.next_activity_id, activity)

    def test_from_task(self):
        form = self._form(self.a3.with_user(self.staff).action_delegate_activity())
        self.assertEqual((form.project_id, form.task_id), (self.p1, self.a3))
        form.summary = 'On A3'
        self.assertEqual(self._create(form).res_id, self.a3.id)

    def test_current_assignee_first(self):
        self.a2.activity_schedule('mail.mail_activity_data_todo', summary='Now', user_id=self.staff.id)
        self.env.invalidate_all()
        form = self._form(self.p1.with_user(self.staff).action_delegate_activity())
        self.assertEqual(form.activity_user_id, self.staff)
        form.task_id = self.a3
        self.assertEqual(form.activity_user_id, self.owner, "nobody on A3: the project manager")

    def test_mismatched_task_is_refused(self):
        Wizard = self.env['mail.activity.create.wizard'].with_user(self.staff)
        values = {'summary': 'Wrong', 'project_id': self.p1.id, 'task_id': self.b1.id,
                  'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
                  'delegation_mode': 'limited', 'project_candidate_ids': [Command.set(self.p1.ids)]}
        with self.assertRaises(UserError):
            Wizard.create(values).action_create_todo()
        with self.assertRaises(UserError):
            Wizard.create({**values, 'project_id': self.p2.id}).action_create_todo()

    def test_open_mode_does_not_need_a_project(self):
        action = self.env['mail.activity.create.wizard'].with_user(self.staff)._delegation_action()
        Wizard = self.env[action['res_model']].with_user(self.staff).with_context(**action['context'])
        form = Form(Wizard, view=action['views'][0][0])
        self.assertFalse(form.project_id or form.task_id)
        form.summary = 'Personal'
        activity = self._create(form)
        self.assertFalse(activity.res_model or activity.project_id)
        form = Form(Wizard, view=action['views'][0][0])
        form.summary = 'On B'
        form.project_id = self.p2
        self.assertEqual(self._create(form).res_id, self.b1.id)

    # ---------------- 從訊息 ----------------
    def test_message_keeps_its_source(self):
        self.channel.write({'project_ids': [Command.link(self.p1.id)]})
        message = self._message()
        form = self._form(message.action_create_activity_from_message())
        self.assertIn('seal certificate', form.summary)
        activity = self._create(form)
        self.assertEqual(activity.source_message_id, message)

    def test_unlinked_channel_keeps_the_original_window(self):
        self.assertFalse(self.channel.project_ids)
        action = self._message().action_create_activity_from_message()
        self.assertEqual(action['views'], [[False, 'form']])
        self.assertNotIn('project_candidate_ids', action['context'])
        form = Form(self.env['mail.activity.create.wizard'].with_user(self.staff).with_context(**action['context']))
        self.assertFalse(form.project_id)
        activity = self.env['mail.activity'].browse(form.save().action_create_todo()['infos']['activity_id'])
        self.assertFalse(activity.res_model or activity.project_id)

    def test_unreadable_projects_are_not_offered(self):
        secret = self.env['project.project'].create({'name': 'Secret', 'privacy_visibility': 'followers'})
        self.channel.sudo().project_ids = secret
        action = self._message().action_create_activity_from_message()
        self.assertNotIn('project_candidate_ids', action['context'])
        self.channel.sudo().project_ids = secret | self.p1
        action = self._message().action_create_activity_from_message()
        self.assertEqual(action['context']['project_candidate_ids'], self.p1.ids)
        # 竄改 context 也選不到
        wizard = self.env['mail.activity.create.wizard'].with_user(self.staff).with_context(
            project_candidate_ids=secret.ids)
        self.assertFalse(wizard.default_get(['project_id', 'project_candidate_ids'])['project_id'])

    def test_finished_projects_come_last(self):
        self.p1.active = False
        self.channel.sudo().project_ids = self.p1 | self.p2
        self.p1.active = True
        self.p1.stage_id = self.env['project.project.stage'].create({'name': 'Closed', 'progress_state': 'closed'})
        self.env.invalidate_all()
        self.assertEqual(self.channel._linked_projects_for_todo().ids, (self.p2 | self.p1).ids)

    # ---------------- 卡片名稱 ----------------
    def test_labels(self):
        todo = self.env.ref('mail.mail_activity_data_todo')
        Activity = self.env['mail.activity']

        def activity(record, **kw):
            return Activity.create({
                'summary': 'L', 'activity_type_id': todo.id, 'user_id': self.staff.id,
                'res_model_id': self.env['ir.model']._get_id(record._name) if record else False,
                'res_id': record.id if record else False, **kw})

        self.p1.project_ref = 'L001'
        on_task, on_project, loose, free = (
            activity(self.a2), activity(self.p1), activity(False, project_id=self.p1.id), activity(False))
        activities = (on_task | on_project | loose | free).with_user(self.staff)
        self.assertEqual(activities.mapped('project_label'), ['L001 Case A'] * 3 + [False])
        self.assertEqual(activities.mapped('step_label'), ['A2', False, False, False])
        # 專案改為機密後，負責人仍看得到待辦，但看不到專案與任務名稱
        self.p1.privacy_visibility = 'followers'
        for record in (self.p1, self.a2):
            record.message_unsubscribe(self.staff.partner_id.ids)
        self.env.invalidate_all()
        activities = (on_task | on_project | loose).with_user(self.staff)
        self.assertEqual(activities.mapped('project_label'), [False] * 3)
        self.assertEqual(activities.mapped('step_label'), [False] * 3)

    def test_compact_card_shows_labels(self):
        view = self.env.ref('dobtor_mail_activity.mail_activity_view_kanban_compact')
        arch = self.env['mail.activity'].with_user(self.staff).get_view(view.id, 'kanban')['arch']
        self.assertIn('project_label', arch)
        standard = self.env.ref('dobtor_mail_activity.mail_activity_view_kanban_schedule')
        self.assertNotIn('project_label', self.env['mail.activity'].get_view(standard.id, 'kanban')['arch'])

    # ---------------- 對話建議 ----------------
    def test_party_projects_are_suggested(self):
        buyer = self.env['res.partner'].create({'name': 'Buyer'})
        role = self.env['project.party.role'].create({'name': 'Buyer'})
        self.env['project.party'].create({'project_id': self.p2.id, 'partner_id': buyer.id, 'role_id': role.id})
        channel = self.env['discuss.channel'].with_user(self.staff).create({
            'name': 'Buyer talk', 'channel_type': 'group',
            'channel_member_ids': [Command.create({'partner_id': buyer.id})]})
        self.assertEqual(channel.suggested_project_ids, self.p2)

    # ---------------- 開窗帶了專案，後來清空 ----------------
    def _open_form(self, **context):
        wizard = self.env['mail.activity.create.wizard'].with_user(self.staff)
        action = wizard._delegation_action(context=context)
        return Form(self.env[action['res_model']].with_user(self.staff).with_context(**action['context']),
                    view=action['views'][0][0])

    def test_cleared_project_is_not_attached(self):
        """「完成並安排下一件」會帶入原本的任務；使用者清空專案後，不可以又掛回那個任務。"""
        context = {'active_model': 'project.task', 'active_id': self.a2.id, 'active_ids': self.a2.ids,
                   'default_project_id': self.p1.id}
        form = self._open_form(**context)
        form.summary = 'Same project'
        activity = self._create(form)
        self.assertEqual((activity.res_model, activity.res_id), ('project.task', self.a2.id))
        form = self._open_form(**context)
        form.project_id = self.p2
        form.summary = 'Other project'
        activity = self._create(form)
        self.assertEqual((activity.res_id, activity.project_id), (self.b1.id, self.p2), '改選後不可掛回原本的任務')
        form = self._open_form(**context)
        form.project_id = self.env['project.project']
        form.summary = 'General office work'
        activity = self._create(form)
        self.assertFalse(activity.res_model or activity.res_id or activity.project_id)

    def test_open_window_shows_the_project_of_the_task(self):
        """待辦的專案欄位空白時也要帶出任務的專案，否則看起來沒有專案，建立後卻掛在任務上。"""
        form = self._open_form(active_model='project.task', active_id=self.a2.id, active_ids=self.a2.ids)
        self.assertEqual(form.project_id, self.p1)

    def test_open_window_keeps_other_documents(self):
        """原本就沒有專案的單據照舊。"""
        self.staff.groups_id = [Command.link(self.env.ref('base.group_partner_manager').id)]  # 在聯絡人上排活動需要
        form = self._open_form(active_model='res.partner', active_id=self.customer.id, active_ids=self.customer.ids)
        self.assertFalse(form.project_id)
        form.summary = 'Call'
        activity = self._create_any(form)
        self.assertEqual((activity.res_model, activity.res_id), ('res.partner', self.customer.id))

    def _create_any(self, form):
        return self.env['mail.activity'].browse(form.save().action_create_todo()['infos']['activity_id'])
