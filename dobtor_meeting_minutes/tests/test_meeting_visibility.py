# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMeetingVisibility(TransactionCase):
    """會議記錄可見範圍：invited（與會者／簽署人）、public（全體內部使用者）。
    兩者只開放讀取；編輯仍限建立者。個人筆記不受影響。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = [cls.env.ref('base.group_user').id,
                  cls.env.ref('dobtor_mail_activity.group_activity_user').id]

        def mk(login):
            return cls.env['res.users'].create({
                'name': login, 'login': login, 'groups_id': [(6, 0, groups)],
            })
        cls.owner = mk('mv_owner')
        cls.attendee = mk('mv_attendee')
        cls.signer = mk('mv_signer')
        cls.outsider = mk('mv_outsider')
        cls.Note = cls.env['note.note']

    def _meeting(self, visibility=None, with_event=True):
        vals = {'memo': '<p>會議</p>', 'note_type': 'meeting'}
        if visibility:
            vals['meeting_visibility'] = visibility
        note = self.Note.with_user(self.owner).create(vals)
        if with_event:
            event = self.env['calendar.event'].create({
                'name': '週會',
                'start': '2026-12-01 02:00:00', 'stop': '2026-12-01 03:00:00',
                'partner_ids': [(6, 0, [self.owner.partner_id.id,
                                        self.attendee.partner_id.id,
                                        self.signer.partner_id.id])],
            })
            note.sudo().write({
                'calendar_event_ids': [(6, 0, event.ids)],
                'signer_ids': [(6, 0, self.signer.partner_id.ids)],
            })
        return note

    def _visible_to(self, note, user):
        return note.id in self.Note.with_user(user).search([('note_type', '=', 'meeting')]).ids

    def test_default_is_public(self):
        note = self._meeting()
        self.assertEqual(note.meeting_visibility, 'public')
        for user in (self.owner, self.attendee, self.signer, self.outsider):
            self.assertTrue(self._visible_to(note, user), user.login)

    def test_invited_only(self):
        note = self._meeting('invited')
        self.assertTrue(self._visible_to(note, self.owner))
        self.assertTrue(self._visible_to(note, self.attendee))
        self.assertTrue(self._visible_to(note, self.signer))
        self.assertFalse(self._visible_to(note, self.outsider))
        with self.assertRaises(AccessError):
            note.with_user(self.outsider).read(['memo'])

    def test_signer_without_event(self):
        note = self._meeting('invited', with_event=False)
        note.sudo().signer_ids = self.signer.partner_id
        self.assertTrue(self._visible_to(note, self.signer))
        self.assertFalse(self._visible_to(note, self.attendee))

    def test_viewers_cannot_edit(self):
        note = self._meeting('public')
        shared = note.with_user(self.outsider)
        self.assertFalse(shared.can_edit_meeting)
        self.assertTrue(note.with_user(self.owner).can_edit_meeting)
        with self.assertRaises(AccessError):
            shared.write({'memo': '<p>竄改</p>'})
        with self.assertRaises(AccessError):
            shared.write({'meeting_visibility': 'invited'})
        with self.assertRaises(AccessError):
            shared.unlink()

    def test_owner_can_switch(self):
        note = self._meeting('public')
        note.with_user(self.owner).meeting_visibility = 'invited'
        self.assertFalse(self._visible_to(note, self.outsider))

    def test_personal_notes_stay_private(self):
        note = self.Note.with_user(self.owner).create({'memo': '<p>私人</p>'})
        self.assertEqual(note.meeting_visibility, 'public')  # 欄位有值但不適用個人筆記
        self.assertNotIn(note.id, self.Note.with_user(self.outsider).search([]).ids)

    def test_children_follow_note(self):
        note = self._meeting('invited')
        seg = self.env['note.transcript.segment'].create({
            'note_id': note.id, 'text': '逐字稿', 'time_start': 0.0,
        })
        Seg = self.env['note.transcript.segment']
        self.assertIn(seg.id, Seg.with_user(self.attendee).search([]).ids)
        self.assertNotIn(seg.id, Seg.with_user(self.outsider).search([]).ids)
        note.meeting_visibility = 'public'
        self.assertIn(seg.id, Seg.with_user(self.outsider).search([]).ids)
        with self.assertRaises(AccessError):
            seg.with_user(self.outsider).write({'text': 'x'})
