# -*- coding: utf-8 -*-
"""追蹤事項（即時帶入、會中更新、上次會議後已結案）與會議事項（客戶版／內部版、多家公司分開、寄出簽核凍結）。"""
from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import HttpCase, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMeetingItems(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        P = cls.env['res.partner']
        cls.acme = P.create({'name': 'ACME 客戶', 'is_company': True})
        cls.acme_contact = P.create({'name': 'ACME 窗口', 'parent_id': cls.acme.id, 'email': 'w@acme.test'})
        cls.beta = P.create({'name': 'Beta 客戶', 'is_company': True})
        cls.beta_contact = P.create({'name': 'Beta 窗口', 'parent_id': cls.beta.id, 'email': 'w@beta.test'})
        # 待辦掛在聯絡人上：建立待辦要能寫聯絡人
        group_user = cls.env.ref('base.group_user') | cls.env.ref('base.group_partner_manager')
        cls.owner = cls.env['res.users'].create({
            'name': '會議記錄者', 'login': 'mm_items_owner', 'email': 'owner@x.test',
            'groups_id': [(6, 0, group_user.ids)]})
        cls.other = cls.env['res.users'].create({
            'name': '其他同仁', 'login': 'mm_items_other', 'email': 'other@x.test',
            'groups_id': [(6, 0, group_user.ids)]})
        cls.event = cls.env['calendar.event'].create({
            'name': '週會', 'start': '2026-12-01 02:00:00', 'stop': '2026-12-01 03:00:00',
            'partner_ids': [(6, 0, (cls.acme_contact | cls.owner.partner_id).ids)],
        })
        cls.note = cls.env['note.note'].create({
            'memo': '<p>ACME 週會</p>', 'note_type': 'meeting', 'user_id': cls.owner.id,
            'calendar_event_ids': [(6, 0, cls.event.ids)],
        })
        cls.todo_type = cls.env.ref('mail.mail_activity_data_todo')
        cls.today = date.today()

    def _activity(self, summary, partner, user=None, **kw):
        vals = {
            'summary': summary,
            'activity_type_id': self.todo_type.id,
            'res_model_id': self.env['ir.model']._get('res.partner').id,
            'res_id': partner.id,
            'partner_id': partner.id,
            'user_id': (user or self.owner).id,
            'date_deadline': self.today + timedelta(days=3),
        }
        vals.update(kw)
        return self.env['mail.activity'].with_user(user or self.owner).create(vals)

    def _action(self, activity, mode, user=None, note=None):
        return activity.with_user(user or self.owner).with_context(
            meeting_note_id=(note or self.note).id, meeting_item_mode=mode).action_meeting_item_update()

    def _update(self, activity, mode, user=None, **vals):
        user = user or self.owner
        action = self._action(activity, mode, user)
        wiz = self.env[action['res_model']].with_user(user).with_context(action['context']).create(vals)
        return wiz.action_confirm()

    def _close(self, activity, user=None, feedback=False):
        """會中結案：開既有完成精靈，按「完成」。"""
        user = user or self.owner
        action = self._action(activity, 'close', user)
        self.assertEqual(action['res_model'], 'mail.activity.done.wizard')
        wiz = self.env[action['res_model']].with_user(user).with_context(action['context']).create(
            {'feedback': feedback})
        return wiz.action_done()

    def _modes(self, activity, user=None, note=None):
        act = activity.with_user(user or self.owner).with_context(meeting_note_id=(note or self.note).id)
        return {m for m in ('close', 'postpone', 'reassign', 'change_state') if act['meeting_can_%s' % m]}

    # ---------------------------------------------------------------- 追蹤事項
    def test_tracking_lists_open_items_of_customer_live(self):
        mine = self._activity('ACME 待辦', self.acme_contact)
        self._activity('Beta 待辦', self.beta)
        done = self._activity('ACME 已完成', self.acme)
        done._action_done()
        self.assertEqual(self.note.customer_partner_ids, self.acme)
        self.assertEqual(self.note.meeting_tracking_activity_ids, mine)
        self.assertEqual(self.note.meeting_tracking_count, 1)
        self.assertEqual(self.note.meeting_tracking_more, 0)
        # 即時查詢：不複製文字
        mine.summary = 'ACME 待辦（改）'
        self.note.invalidate_recordset(['meeting_tracking_activity_ids'])
        self.assertEqual(self.note.meeting_tracking_activity_ids.summary, 'ACME 待辦（改）')
        self.assertEqual(mine.meeting_item_kind, 'todo')
        self.assertTrue(mine.meeting_item_state)

    def test_tracking_all_activity_types_and_shows_more_count(self):
        """所有安排動作都列（電話、會議、自訂）；超過上限顯示還有幾筆。"""
        call = self.env.ref('mail.mail_activity_data_call')
        c = self._activity('打電話', self.acme, activity_type_id=call.id, date_deadline=self.today)
        a = self._activity('待辦一', self.acme, date_deadline=self.today + timedelta(days=1))
        b = self._activity('待辦二', self.acme, date_deadline=self.today + timedelta(days=9))
        self.assertEqual(self.note.meeting_tracking_activity_ids, c | a | b)
        with patch('odoo.addons.dobtor_meeting_minutes.models.note_meeting_item.TRACKING_LIMIT', 1):
            self.note.invalidate_recordset(['meeting_tracking_activity_ids', 'meeting_tracking_more'])
            self.assertEqual(self.note.meeting_tracking_activity_ids, c, '依期限排序取前幾筆')
            self.assertEqual(self.note.meeting_tracking_more, 2)

    def test_tracking_empty_without_customer(self):
        self._activity('ACME 待辦', self.acme)
        note = self.env['note.note'].create({'memo': '<p>內部會議</p>', 'note_type': 'meeting'})
        self.assertFalse(note.meeting_tracking_activity_ids)
        personal = self.env['note.note'].create({'memo': '<p>個人筆記</p>'})
        self.assertFalse(personal.meeting_tracking_activity_ids)

    def test_closed_since_last_meeting(self):
        """上一份同客戶、會議時間早於本次的最近一份會議記錄之後結案的才列（依會議時間，不是建立順序）；
        沒有上一份就 14 天內。"""
        old = self._activity('上次會議前結案', self.acme)
        new = self._activity('上次會議後結案', self.acme)
        (old | new)._action_done()
        old.with_context(active_test=False).sudo().write({'done_date': datetime(2026, 11, 25, 2, 0)})
        new.with_context(active_test=False).sudo().write({'done_date': datetime(2026, 11, 29, 2, 0)})

        def prev_meeting(start):
            event = self.env['calendar.event'].create({
                'name': '上次週會', 'start': start, 'stop': start.replace('02:00', '03:00'),
                'partner_ids': [(6, 0, (self.acme_contact | self.owner.partner_id).ids)]})
            return self.env['note.note'].create({'memo': '<p>上次</p>', 'note_type': 'meeting',
                                                 'user_id': self.owner.id,
                                                 'calendar_event_ids': [(6, 0, event.ids)]})
        prev_meeting('2026-11-28 02:00:00')   # 先建、會議時間較晚 → 這才是「上一份」
        prev_meeting('2026-11-20 02:00:00')   # 後建、會議時間較早
        closed = self.note.meeting_recent_closed_activity_ids
        self.assertIn(new, closed)
        self.assertNotIn(old, closed)
        self.assertEqual(new.with_context(active_test=False).meeting_item_closed_on, date(2026, 11, 29))
        # 沒有上一份：14 天內
        note2 = self.env['note.note'].create({'memo': '<p>Beta</p>', 'note_type': 'meeting',
                                              'customer_partner_ids': [(6, 0, self.beta.ids)]})
        recent = self._activity('Beta 剛結案', self.beta)
        recent._action_done()
        self.assertIn(recent, note2.meeting_recent_closed_activity_ids)

    def _assert_confirmed(self, activity, needle):
        activity = activity.with_context(active_test=False)
        self.assertIn(self.note, activity.note_ids, '會議記錄加入參考資料')
        bodies = activity.message_ids.mapped('body')
        hit = [b for b in bodies if '2026-12-01' in str(b) and 'ACME 週會' in str(b)]
        self.assertTrue(hit, '留言「於 2026-12-01 會議（ACME 週會）確認」: %s' % bodies)
        self.assertIn(needle, str(hit[0]))

    def test_close_in_meeting_uses_done_wizard(self):
        act = self._activity('要結案的', self.acme)
        self._close(act, feedback='客戶同意結案')
        self.assertFalse(act.active)
        self.assertEqual(act.activity_status, 'done')
        self._assert_confirmed(act, '客戶同意結案')
        self.note.invalidate_recordset(['meeting_tracking_activity_ids'])
        self.assertNotIn(act, self.note.meeting_tracking_activity_ids)

    def test_done_without_meeting_context_leaves_no_note(self):
        act = self._activity('一般完成', self.acme)
        act._action_done(feedback='ok')
        self.assertNotIn(self.note, act.with_context(active_test=False).note_ids)

    def test_postpone_in_meeting(self):
        act = self._activity('要延後的', self.acme)
        new = self.today + timedelta(days=14)
        self._update(act, 'postpone', new_deadline=new)
        self.assertEqual(act.date_deadline, new)
        self.assertTrue(act.active)
        self._assert_confirmed(act, str(new))

    def test_meeting_owner_updates_others_todo(self):
        """會議記錄擁有者可以更新別人建立、別人負責的待辦（會中入口以 sudo 執行，確認留言是稽核紀錄）。"""
        act = self._activity('別人的待辦', self.acme, user=self.other)
        self.assertEqual((act.create_uid, act.user_id), (self.other, self.other))
        self.assertEqual(self._modes(act), {'close', 'postpone', 'reassign'})
        new = self.today + timedelta(days=9)
        self._update(act, 'postpone', new_deadline=new)
        self.assertEqual(act.date_deadline, new)
        # 一般入口照舊：不是建立者不能直接改截止日
        with self.assertRaises(UserError):
            act.with_user(self.owner).write({'date_deadline': self.today + timedelta(days=20)})
        self._update(act, 'reassign', new_user_id=self.owner.id)
        self.assertEqual(act.user_id, self.owner)
        other_act = self._activity('別人的待辦二', self.acme, user=self.other)
        self._close(other_act, feedback='會中確認完成')
        self.assertEqual(other_act.activity_status, 'done')
        self._assert_confirmed(other_act, '會中確認完成')

    def test_reassign_in_meeting_keeps_record(self):
        act = self._activity('要改派的', self.acme)
        self._update(act, 'reassign', new_user_id=self.other.id)
        self.assertTrue(act.active, '同一筆，不是取消重建')
        self.assertEqual(act.user_id, self.other)
        history = self.env['mail.activity.assignment.history'].sudo().search([('activity_id', '=', act.id)])
        self.assertTrue(history.filtered(lambda h: h.new_user_id == self.other))
        self._assert_confirmed(act, self.other.name)

    def test_only_minutes_owner_can_update(self):
        act = self._activity('ACME 待辦', self.acme)
        self.assertFalse(self._modes(act, user=self.other))
        with self.assertRaises(AccessError):
            self._action(act, 'close', user=self.other)
        with self.assertRaises(AccessError):
            self._update(act, 'postpone', user=self.other, new_deadline=self.today)
        self.assertTrue(act.active)

    def test_unrelated_activity_cannot_be_updated_from_own_minutes(self):
        """自己建一份會議記錄（別的客戶），不能拿它對無關的待辦做任何會中更新（含 sudo 路徑）。"""
        act = self._activity('ACME 待辦', self.acme)
        mine = self.env['note.note'].with_user(self.other).create({
            'memo': '<p>Beta 會議</p>', 'note_type': 'meeting', 'customer_partner_ids': [(6, 0, self.beta.ids)]})
        self.assertNotIn(act, mine.meeting_tracking_activity_ids)
        self.assertFalse(self._modes(act, user=self.other, note=mine))
        for mode in ('close', 'postpone', 'reassign'):
            with self.assertRaises(AccessError, msg=mode):
                self._action(act, mode, user=self.other, note=mine)
        Wizard = self.env['note.meeting.item.update.wizard'].with_user(self.other)
        for mode, vals in (('postpone', {'new_deadline': self.today}), ('reassign', {'new_user_id': self.other.id})):
            wiz = Wizard.with_context(meeting_note_id=mine.id, meeting_activity_id=act.id,
                                      meeting_item_mode=mode).create(vals)
            with self.assertRaises(AccessError, msg=mode):
                wiz.action_confirm()
        with self.assertRaises(AccessError):
            act.with_user(self.other).with_context(meeting_confirm_note_id=mine.id)._action_done()
        with self.assertRaises(AccessError):
            act.with_user(self.other)._meeting_item_confirmed(mine, 'x')
        self.assertTrue(act.active)
        self.assertNotIn(mine, act.note_ids)

    def test_approval_todo_cannot_be_closed_from_meeting(self):
        act = self._activity('簽核待辦', self.acme)
        Activity = type(self.env['mail.activity'])
        with patch.object(Activity, '_meeting_is_approval', lambda self: True):
            self.assertEqual(self._modes(act), {'postpone'}, '簽核待辦不能結案、改派')
            with self.assertRaises(AccessError):
                self._action(act, 'close')
            with self.assertRaises(AccessError):
                act.with_user(self.owner).with_context(meeting_confirm_note_id=self.note.id)._action_done()
        self.assertTrue(act.active)
        if 'bpmn.activity.link' in self.env:
            self.assertFalse(act._meeting_is_approval())

    def test_assignee_updates_own_item_from_minutes(self):
        """事項自己的負責人（看得到這份會議記錄）可以在會議記錄上延後、結案自己的事項，不能改派。"""
        act = self._activity('其他同仁負責', self.acme, user_id=self.other.id)
        self.assertEqual((act.create_uid, act.user_id), (self.owner, self.other))
        self.assertEqual(self._modes(act, user=self.other), {'close', 'postpone'})
        new = self.today + timedelta(days=11)
        self._update(act, 'postpone', user=self.other, new_deadline=new)
        self.assertEqual(act.date_deadline, new, '不是建立者也能在會中延後自己的事項')
        self._close(act, user=self.other, feedback='我做完了')
        self.assertEqual(act.activity_status, 'done')
        self._assert_confirmed(act, '我做完了')
        others = self._activity('別人的', self.acme)
        self.assertFalse(self._modes(others, user=self.other))

    def test_locked_minutes_hide_meeting_updates(self):
        act = self._activity('ACME 待辦', self.acme)
        self.assertEqual(self._modes(act), {'close', 'postpone', 'reassign'})
        note = self.note.with_user(self.owner)
        self.assertIn(act, note.meeting_tracking_close_ids, '列上按鈕依每列計算')
        self.assertIn(act, note.meeting_tracking_postpone_ids)
        self.assertNotIn(act, note.meeting_tracking_state_ids, '一般待辦沒有「變更狀態」')
        self.assertFalse(self.note.with_user(self.other).meeting_tracking_close_ids, '不是擁有者：全部不顯示')
        self.note.write({'state': 'sent'})
        self.assertTrue(self.note.is_locked)
        act.invalidate_recordset()
        self.assertFalse(self._modes(act), '寄出簽核後按鈕全部隱藏，改用一般流程')
        note.invalidate_recordset()
        self.assertFalse(note.meeting_tracking_close_ids)
        with self.assertRaises(AccessError):
            self._update(act, 'postpone', new_deadline=self.today)

    def test_meeting_date_is_latest_started_event(self):
        past = self.env['calendar.event'].create({
            'name': '續會', 'start': '2026-12-03 02:00:00', 'stop': '2026-12-03 03:00:00'})
        future = self.env['calendar.event'].create({
            'name': '下次', 'start': fields.Datetime.now() + timedelta(days=30),
            'stop': fields.Datetime.now() + timedelta(days=30, hours=1)})
        self.note.calendar_event_ids = [(4, past.id), (4, future.id)]
        self.assertEqual(self.note._meeting_date_str(), '2026-12-03')
        self.note.calendar_event_ids = [(6, 0, future.ids)]
        self.assertEqual(self.note._meeting_date_str(),
                         fields.Date.to_string(fields.Date.context_today(self.note)), '沒有已開始的用今天')

    # ---------------------------------------------------------------- 會議事項
    def _add_items(self):
        a = self._activity('對外事項', self.acme)
        b = self._activity('內部待辦', self.acme)
        for act in (a, b):
            act.with_user(self.owner).with_context(meeting_note_id=self.note.id).action_meeting_item_add()
        items = self.note.meeting_item_ids
        self.assertEqual(items.activity_id, a | b)
        items.filtered(lambda i: i.activity_id == a).customer_visible = True
        return a, b

    def test_items_customer_and_internal_tables(self):
        a, b = self._add_items()
        self.assertEqual(set(self.note.meeting_item_ids.mapped('kind')), {'todo'})
        # 加第二次不重複
        a.with_user(self.owner).with_context(meeting_note_id=self.note.id).action_meeting_item_add()
        self.assertEqual(len(self.note.meeting_item_ids), 2)
        customer = self.note._meeting_item_rows('customer')
        internal = self.note._meeting_item_rows('internal')
        self.assertEqual([r['summary'] for r in customer], ['對外事項'])
        self.assertEqual([r['summary'] for r in internal], ['對外事項', '內部待辦'])
        self.assertEqual(customer[0]['user'], self.owner.name)
        self.assertEqual(customer[0]['deadline'], str(a.date_deadline))
        self.note.invalidate_recordset(['meeting_items_customer_html', 'meeting_items_internal_html'])
        self.assertIn('對外事項', self.note.meeting_items_customer_html)
        self.assertNotIn('內部待辦', self.note.meeting_items_customer_html)
        self.assertIn('內部待辦', self.note.meeting_items_internal_html)

    def test_items_not_touched_by_apply_summary(self):
        self._add_items()
        before = self.note.meeting_item_ids
        self.note.write({'meeting_summary': '<h3>會議重點</h3><p>摘要</p>'})
        self.note.action_apply_summary_to_memo()
        self.assertIn('摘要', self.note.memo)
        self.assertEqual(self.note.meeting_item_ids, before)

    def test_create_new_item_through_create_wizard(self):
        action = self.note.with_user(self.owner).action_meeting_item_create()
        self.assertEqual(action['res_model'], 'mail.activity.create.wizard')
        wiz = self.env['mail.activity.create.wizard'].with_user(self.owner).with_context(
            action['context']).create({
                'summary': '會中新增的待辦',
                'activity_type_id': self.todo_type.id,
                'date_deadline': self.today,
            })
        self.assertFalse(wiz.res_known, '會議記錄不是待辦的目標文件')
        wiz.action_create_todo()
        item = self.note.meeting_item_ids
        self.assertEqual(item.activity_id.summary, '會中新增的待辦')
        self.assertIn(self.note, item.activity_id.note_ids)

    def test_send_for_signature_freezes_snapshot_and_mails_customer_table(self):
        a, b = self._add_items()
        self.note.write({'signer_ids': [(6, 0, self.acme_contact.ids)]})
        self.note.with_user(self.owner).action_send_for_signature()
        self.assertEqual(self.note.state, 'sent')
        items = self.note.meeting_item_ids
        self.assertTrue(all(items.mapped('snapshot_taken')))
        mail = self.env['mail.mail'].sudo().search(
            [('model', '=', 'note.note'), ('res_id', '=', self.note.id)], order='id desc', limit=1)
        self.assertIn('對外事項', mail.body_html)
        self.assertNotIn('內部待辦', mail.body_html, '客戶版不列內部待辦')
        # 快照：之後的變化不影響這份事項表
        a.write({'summary': '對外事項（會後改名）'})
        a._action_done()
        items.invalidate_recordset()
        self.assertEqual(self.note._meeting_item_rows('customer')[0]['summary'], '對外事項')
        # 鎖定：不能增刪改
        with self.assertRaises(UserError):
            items[0].with_user(self.owner).write({'customer_visible': False})
        with self.assertRaises(UserError):
            items.with_user(self.owner).unlink()
        # 重設草稿回到即時
        self.note.with_user(self.owner).action_reset_to_draft()
        items.invalidate_recordset()
        self.assertFalse(any(items.mapped('snapshot_taken')))
        self.assertEqual(self.note._meeting_item_rows('customer')[0]['summary'], '對外事項（會後改名）')

    def test_reset_draft_keeps_snapshot_of_deleted_item(self):
        a, b = self._add_items()
        self.note.write({'signer_ids': [(6, 0, self.acme_contact.ids)]})
        self.note.with_user(self.owner).action_send_for_signature()
        a.sudo().unlink()
        item = self.note.meeting_item_ids.filtered(lambda i: not i.activity_id)
        self.assertTrue(item.snapshot_taken)
        self.assertTrue(item.customer_visible)
        self.note.with_user(self.owner).action_reset_to_draft()
        self.assertTrue(item.snapshot_taken, '提報／待辦已刪除：保留快照')
        self.assertFalse(item.customer_visible, '保留快照的已刪除事項：客戶可見改為關')
        self.assertEqual(item.display_summary, '對外事項')
        self.assertFalse(self.note.meeting_item_ids.filtered('activity_id').snapshot_taken)

    def test_multiple_companies_split_per_recipient(self):
        """客戶版一律依收件人公司：每位簽核人只看到自己公司的；共用 PDF 註明另寄；
        簽核人分屬多家公司時，沒有所屬公司的事項要先指定公司；簽核時留下他看到的事項列。"""
        event = self.env['calendar.event'].create({
            'name': '三方會議', 'start': '2026-12-01 02:00:00', 'stop': '2026-12-01 03:00:00',
            'partner_ids': [(6, 0, (self.acme_contact | self.beta_contact | self.owner.partner_id).ids)]})
        note = self.env['note.note'].create({
            'memo': '<p>三方會議</p>', 'note_type': 'meeting', 'user_id': self.owner.id,
            'calendar_event_ids': [(6, 0, event.ids)],
            'signer_ids': [(6, 0, (self.acme_contact | self.beta_contact).ids)]})
        a = self._activity('ACME 的事', self.acme)
        b = self._activity('Beta 的事', self.beta)
        shared_act = self._activity('沒有客戶的事', self.acme, partner_id=False,
                                    res_model_id=self.env['ir.model']._get('note.note').id, res_id=note.id)
        self.assertFalse(shared_act.partner_id)
        note.with_user(self.owner)._meeting_item_add(a | b | shared_act)
        note.meeting_item_ids.write({'customer_visible': True})
        summaries = lambda partner: [r['summary'] for r in note._meeting_item_rows('customer', partner)]
        self.assertEqual(summaries(self.acme_contact), ['ACME 的事'])
        self.assertEqual(summaries(self.beta_contact), ['Beta 的事'])
        shared = note._meeting_items_customer()
        self.assertEqual((shared['rows'], shared['split']), ([], True))
        # 寄給某位簽核人的信附的 PDF：context 帶收件人
        self.assertEqual([r['summary'] for r in note.with_context(
            meeting_items_partner_id=self.beta_contact.id)._meeting_items_customer()['rows']], ['Beta 的事'])
        shared_item = note.meeting_item_ids.filtered(lambda i: i.activity_id == shared_act)
        self.assertEqual(note._meeting_items_unassigned(), shared_item, '沒有所屬公司：提醒指定')
        html = self.env['ir.actions.report']._render_qweb_html(
            'dobtor_meeting_minutes.action_report_meeting_minutes', note.ids)[0].decode()
        self.assertIn('事項表依收件公司另寄', html)
        self.assertNotIn('ACME 的事', html)
        # 指定所屬公司後才寄給那家
        shared_item.partner_id = self.acme
        self.assertFalse(note._meeting_items_unassigned())
        self.assertEqual(summaries(self.acme_contact), ['ACME 的事', '沒有客戶的事'])
        # 寄出：每位簽核人的信只有自己公司的
        note.with_user(self.owner).action_send_for_signature()
        mails = self.env['mail.mail'].sudo().search([('model', '=', 'note.note'), ('res_id', '=', note.id)])
        acme_mail = mails.filtered(lambda m: self.acme_contact in m.recipient_ids)
        beta_mail = mails.filtered(lambda m: self.beta_contact in m.recipient_ids)
        self.assertIn('ACME 的事', acme_mail.body_html)
        self.assertNotIn('Beta 的事', acme_mail.body_html)
        self.assertIn('Beta 的事', beta_mail.body_html)
        self.assertNotIn('ACME 的事', beta_mail.body_html)
        # 簽核留存：簽核人簽的時候看到的事項列
        sig = note.signature_ids.filtered(lambda s: s.partner_id == self.beta_contact)
        sig.action_sign('Beta 窗口', 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')
        self.assertEqual([r['summary'] for r in sig.meeting_items_json], ['Beta 的事'])

    def test_customer_version_follows_recipient_company(self):
        """單一客戶也照收件人公司過濾：別家公司的事項不列，並提醒沒有收件人。"""
        self.note.write({'signer_ids': [(6, 0, self.acme_contact.ids)]})
        a = self._activity('ACME 的事', self.acme)
        b = self._activity('Beta 的事', self.beta)
        self.note.with_user(self.owner)._meeting_item_add(a | b)
        self.note.meeting_item_ids.write({'customer_visible': True})
        self.assertEqual([r['summary'] for r in self.note._meeting_item_rows('customer', self.acme_contact)],
                         ['ACME 的事'])
        self.assertEqual([r['summary'] for r in self.note._meeting_items_customer()['rows']], ['ACME 的事'])
        self.assertFalse(self.note._meeting_items_customer()['split'], '只有一家公司收件：不註明另寄')
        self.assertEqual(self.note._meeting_items_no_recipient().activity_id, b)
        res = self.note.with_user(self.owner).action_send_for_signature()
        self.assertIn('Beta 的事', res['params']['message'])

    def test_report_contains_customer_table_only(self):
        self._add_items()
        html = self.env['ir.actions.report']._render_qweb_html(
            'dobtor_meeting_minutes.action_report_meeting_minutes', self.note.ids)[0].decode()
        self.assertIn('會議事項', html)
        self.assertIn('對外事項', html)
        self.assertNotIn('內部待辦', html)

    def test_pdf_legacy_section_only_for_internal_meetings(self):
        """有外部（客戶）簽核人：PDF 不印舊「待辦事項」段落；內部會議照舊列出記錄上的待辦。"""
        todo = self._activity('掛在會議記錄的內部待辦', self.acme, note_id=self.note.id)
        self.assertEqual(self.note._meeting_legacy_activities(), todo, '沒有外部簽核人：照舊列')
        self.note.write({'signer_ids': [(6, 0, self.owner.partner_id.ids)]})
        self.assertEqual(self.note._meeting_legacy_activities(), todo, '只有內部簽核人：照舊列')
        self.note.write({'signer_ids': [(6, 0, self.acme_contact.ids)]})
        self.assertFalse(self.note._meeting_legacy_activities())
        html = self.env['ir.actions.report']._render_qweb_html(
            'dobtor_meeting_minutes.action_report_meeting_minutes', self.note.ids)[0].decode()
        self.assertNotIn('掛在會議記錄的內部待辦', html)

    def test_items_follow_meeting_visibility(self):
        self._add_items()
        self.assertEqual(len(self.env['note.meeting.item'].with_user(self.other).search(
            [('note_id', '=', self.note.id)])), 2, '公開會議記錄：其他同仁可讀')
        self.note.meeting_visibility = 'invited'
        self.assertFalse(self.env['note.meeting.item'].with_user(self.other).search(
            [('note_id', '=', self.note.id)]))
        with self.assertRaises(AccessError):
            self.env['note.meeting.item'].with_user(self.other).create({
                'note_id': self.note.id, 'activity_id': self._activity('x', self.acme).id})


@tagged('post_install', '-at_install')
class TestMeetingItemsTour(HttpCase):

    def test_close_from_tracking_items_in_browser(self):
        admin = self.env.ref('base.user_admin')
        acme = self.env['res.partner'].create({'name': 'Tour ACME', 'is_company': True})
        contact = self.env['res.partner'].create({'name': 'Tour contact', 'parent_id': acme.id})
        event = self.env['calendar.event'].create({
            'name': 'Tour meeting', 'start': '2026-12-01 02:00:00', 'stop': '2026-12-01 03:00:00',
            'partner_ids': [(6, 0, (contact | admin.partner_id).ids)]})
        note = self.env['note.note'].create({
            'memo': '<p>Tour weekly</p>', 'note_type': 'meeting', 'user_id': admin.id,
            'calendar_event_ids': [(6, 0, event.ids)]})
        todo = self.env.ref('mail.mail_activity_data_todo')

        def act(summary):
            return self.env['mail.activity'].with_user(admin).create({
                'summary': summary, 'activity_type_id': todo.id,
                'res_model_id': self.env['ir.model']._get('res.partner').id, 'res_id': acme.id,
                'partner_id': acme.id, 'user_id': admin.id, 'date_deadline': date.today()})

        tracked = act('Tour tracked item')
        item = act('Tour customer item')
        note.with_user(admin)._meeting_item_add(item)
        note.meeting_item_ids.customer_visible = True
        self.start_tour('/odoo/note.note/%d' % note.id, 'dobtor_meeting_items_tour', login='admin')
        self.assertFalse(tracked.active)
        self.assertIn(note, tracked.with_context(active_test=False).note_ids)
