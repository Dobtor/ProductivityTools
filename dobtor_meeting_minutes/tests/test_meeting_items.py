# -*- coding: utf-8 -*-
"""追蹤事項（即時帶入、會中更新）與會議事項（客戶版／內部版、寄出簽核凍結）。"""
from datetime import date, timedelta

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

    def _activity(self, summary, partner, **kw):
        vals = {
            'summary': summary,
            'activity_type_id': self.todo_type.id,
            'res_model_id': self.env['ir.model']._get('res.partner').id,
            'res_id': partner.id,
            'partner_id': partner.id,
            'user_id': self.owner.id,
            'date_deadline': self.today + timedelta(days=3),
        }
        vals.update(kw)
        return self.env['mail.activity'].with_user(self.owner).create(vals)

    def _update(self, activity, mode, user=None, **vals):
        user = user or self.owner
        action = activity.with_user(user).with_context(
            meeting_note_id=self.note.id, meeting_item_mode=mode).action_meeting_item_update()
        wiz = self.env[action['res_model']].with_user(user).with_context(action['context']).create(vals)
        return wiz.action_confirm()

    # ---------------------------------------------------------------- 追蹤事項
    def test_tracking_lists_open_items_of_customer_live(self):
        mine = self._activity('ACME 待辦', self.acme_contact)
        self._activity('Beta 待辦', self.beta)
        done = self._activity('ACME 已完成', self.acme)
        done._action_done()
        self.assertEqual(self.note.customer_partner_ids, self.acme)
        self.assertEqual(self.note.meeting_tracking_activity_ids, mine)
        self.assertEqual(self.note.meeting_tracking_count, 1)
        # 即時查詢：不複製文字
        mine.summary = 'ACME 待辦（改）'
        self.note.invalidate_recordset(['meeting_tracking_activity_ids'])
        self.assertEqual(self.note.meeting_tracking_activity_ids.summary, 'ACME 待辦（改）')
        self.assertEqual(mine.meeting_item_kind, 'todo')
        self.assertTrue(mine.meeting_item_state)

    def test_tracking_empty_without_customer(self):
        self._activity('ACME 待辦', self.acme)
        note = self.env['note.note'].create({'memo': '<p>內部會議</p>', 'note_type': 'meeting'})
        self.assertFalse(note.meeting_tracking_activity_ids)
        personal = self.env['note.note'].create({'memo': '<p>個人筆記</p>'})
        self.assertFalse(personal.meeting_tracking_activity_ids)

    def _assert_confirmed(self, activity, needle):
        activity = activity.with_context(active_test=False)
        self.assertIn(self.note, activity.note_ids, '會議記錄加入參考資料')
        bodies = activity.message_ids.mapped('body')
        hit = [b for b in bodies if '2026-12-01' in str(b) and 'ACME 週會' in str(b)]
        self.assertTrue(hit, '留言「於 2026-12-01 會議（ACME 週會）確認」: %s' % bodies)
        self.assertIn(needle, str(hit[0]))

    def test_close_in_meeting(self):
        act = self._activity('要結案的', self.acme)
        self._update(act, 'close', comment='客戶同意結案')
        self.assertFalse(act.active)
        self.assertEqual(act.activity_status, 'done')
        self._assert_confirmed(act, '客戶同意結案')
        self.note.invalidate_recordset(['meeting_tracking_activity_ids'])
        self.assertNotIn(act, self.note.meeting_tracking_activity_ids)

    def test_postpone_in_meeting(self):
        act = self._activity('要延後的', self.acme)
        new = self.today + timedelta(days=14)
        self._update(act, 'postpone', new_deadline=new)
        self.assertEqual(act.date_deadline, new)
        self.assertTrue(act.active)
        self._assert_confirmed(act, str(new))

    def test_postpone_keeps_creator_only_rule(self):
        """截止日只有建立者可改（既有規則）：會議記錄者不是建立者時照樣擋下。"""
        act = self._activity('別人建的', self.acme)
        self.assertNotEqual(act.create_uid, self.other)
        self.note.write({'user_id': self.other.id})
        with self.assertRaises(UserError):
            self._update(act, 'postpone', user=self.other, new_deadline=self.today + timedelta(days=9))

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
        with self.assertRaises(AccessError):
            self._update(act, 'close', user=self.other)
        self.assertTrue(act.active)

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

    def test_report_contains_customer_table_only(self):
        self._add_items()
        html = self.env['ir.actions.report']._render_qweb_html(
            'dobtor_meeting_minutes.action_report_meeting_minutes', self.note.ids)[0].decode()
        self.assertIn('會議事項', html)
        self.assertIn('對外事項', html)
        self.assertNotIn('內部待辦', html)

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
