# -*- coding: utf-8 -*-
import json
import re
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestRecordingUpload(HttpCase):
    """/meeting_minutes/recording/upload：multipart 直接上傳原始音檔（分段錄音每段各傳一次）"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='rec_up', password='rec_up_pw',
                                 groups='base.group_user')
        cls.other = new_test_user(cls.env, login='rec_other', password='rec_other_pw',
                                  groups='base.group_user')
        cls.note = cls.env['note.note'].with_user(cls.user).create({
            'memo': '<p>m</p>', 'note_type': 'meeting'})

    def _post(self, data, audio=b'OggS-fake-audio'):
        res = self.url_open('/meeting_minutes/recording/upload', data={
            'csrf_token': self.csrf_token(), **data,
        }, files={'audio': ('recording.webm', audio, 'audio/webm')})
        return res.status_code, json.loads(res.text)

    def csrf_token(self):
        # 與前端 odoo.csrf_token 相同：取自後台頁面
        page = self.url_open('/odoo').text
        return re.search(r'csrf_token: "([^"]+)"', page).group(1)

    def test_upload_two_segments(self):
        self.authenticate('rec_up', 'rec_up_pw')
        for i, start in enumerate(('2026-12-04T08:00:00.000Z', '2026-12-04T08:10:00.000Z')):
            status, body = self._post({
                'note_id': str(self.note.id), 'duration': '600', 'file_format': 'webm',
                'record_start': start, 'record_end': start.replace(':00.000Z', ':59.000Z'),
            })
            self.assertEqual(status, 200, body)
            self.assertIn('id', body)
        recs = self.note.recording_ids.sorted('record_start')
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs.mapped('file_size'), [15, 15])
        self.assertEqual(recs[0].attachment_id.raw, b'OggS-fake-audio')
        self.assertEqual(recs[1].time_offset, 600.0, '第二段接在第一段後面 10 分鐘')

    def test_other_user_cannot_upload(self):
        self.authenticate('rec_other', 'rec_other_pw')
        status, body = self._post({'note_id': str(self.note.id), 'duration': '1'})
        self.assertEqual(status, 400)
        self.assertTrue(body['error'])
        self.assertFalse(self.note.recording_ids)

    def test_too_large_rejected(self):
        self.authenticate('rec_up', 'rec_up_pw')
        with patch('odoo.addons.dobtor_meeting_minutes.models.note_recording.MAX_FILE_SIZE', 4):
            status, body = self._post({'note_id': str(self.note.id), 'duration': '1'})
        self.assertEqual(status, 400)
        self.assertIn('too large', body['error'])

    def test_bad_format_sanitized(self):
        self.authenticate('rec_up', 'rec_up_pw')
        status, body = self._post({'note_id': str(self.note.id), 'file_format': '../x.html'})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.note.recording_ids.file_format, 'webm')

    def test_legacy_base64_still_works(self):
        import base64
        res = self.env['note.recording'].with_user(self.user).create_from_browser({
            'note_id': self.note.id, 'audio_base64': base64.b64encode(b'abc').decode(),
            'duration': 3, 'file_format': 'webm'})
        self.assertEqual(self.env['note.recording'].browse(res['id']).file_size, 3)

    def test_tour_segmented_recording(self):
        """錄音每段自動切開、逐段上傳（假麥克風、每段 2 秒）"""
        note = self.env['note.note'].create({'memo': '<p>週會</p>', 'note_type': 'meeting'})
        self.start_tour(f'/odoo/action-dobtor_meeting_minutes.action_meeting_minutes/{note.id}',
                        'dobtor_meeting_recorder_segments_tour', login='admin', timeout=120)
        recs = note.recording_ids.sorted('record_start')
        self.assertGreaterEqual(len(recs), 3)
        self.assertTrue(all(r.file_size > 0 for r in recs))
        self.assertTrue(all(r.file_format == 'webm' for r in recs))
        offsets = recs.mapped('time_offset')
        self.assertEqual(offsets, sorted(offsets))

    def test_tour_upload_failure_keeps_audio(self):
        note = self.env['note.note'].create({'memo': '<p>週會</p>', 'note_type': 'meeting'})
        self.start_tour(f'/odoo/action-dobtor_meeting_minutes.action_meeting_minutes/{note.id}',
                        'dobtor_meeting_recorder_failure_tour', login='admin', timeout=120)
        self.assertEqual(len(note.recording_ids), 1)

    def test_tour_leaving_while_recording_asks_first(self):
        note = self.env['note.note'].create({'memo': '<p>週會</p>', 'note_type': 'meeting'})
        self.start_tour(f'/odoo/action-dobtor_meeting_minutes.action_meeting_minutes/{note.id}',
                        'dobtor_meeting_recorder_leave_tour', login='admin', timeout=120)
        self.assertEqual(len(note.recording_ids), 1, '離開前把最後一段存好')
        self.assertFalse(note.recording_ids.more_expected)
