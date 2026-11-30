"""會議記錄分享連結：未登入訪客帶 access_token 要看得到，錯的 token 看不到。

★ 2026-11-30 admin.dobtor.com 回報「訪客未登入看不到會議記錄」：根因是別的模組
  （dobtor_doc_editor）覆寫了 CustomerPortal 的通用存取檢查。這支測試在同時安裝
  其他 portal 模組的環境跑，就能抓到這類「別人把我的分享連結弄壞」。
"""
from odoo.tests.common import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestMeetingShareLink(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.note = cls.env['note.note'].create({'name': '分享連結測試會議', 'note_type': 'meeting'})
        cls.token = cls.note._portal_ensure_token()

    def test_guest_with_token_sees_meeting(self):
        resp = self.url_open(f'/my/meeting/{self.note.id}?access_token={self.token}', allow_redirects=False)
        self.assertEqual(resp.status_code, 200, resp.headers.get('Location'))
        self.assertIn('分享連結測試會議', resp.text)

    def test_guest_with_wrong_token_redirected(self):
        resp = self.url_open(f'/my/meeting/{self.note.id}?access_token=wrong-token', allow_redirects=False)
        self.assertIn(resp.status_code, (302, 303))
        self.assertNotIn('分享連結測試會議', resp.text)

    def test_guest_without_token_redirected(self):
        resp = self.url_open(f'/my/meeting/{self.note.id}', allow_redirects=False)
        self.assertIn(resp.status_code, (302, 303))
