# -*- coding: utf-8 -*-
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import HttpCase, TransactionCase, new_test_user, tagged

AUTHOR = 'dobtor_meeting_minutes.group_interactive_page_author'
HTML = '<!DOCTYPE html><html><body><script>1</script><p>互動頁</p></body></html>'


@tagged('post_install', '-at_install')
class TestInteractivePage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.author = new_test_user(cls.env, 'ip_author', groups='base.group_user,' + AUTHOR)
        cls.author2 = new_test_user(cls.env, 'ip_author2', groups='base.group_user,' + AUTHOR)
        cls.plain = new_test_user(cls.env, 'ip_plain', groups='base.group_user')
        cls.manager = new_test_user(
            cls.env, 'ip_manager', groups='dobtor_mail_activity.group_activity_manager')
        cls.note = cls.env['note.note'].with_user(cls.author).create({'memo': '<p>筆記</p>'})

    def _page(self, user):
        return self.env['note.interactive.page'].with_user(user)

    def test_author_saves_and_html_is_kept_verbatim(self):
        pid = self._page(self.author).save_page(self.note.id, '示範', HTML)
        data = self._page(self.author).load_page(pid)
        self.assertEqual(data['html'], HTML, 'JavaScript 不可被清掉')
        self.assertTrue(data['can_edit'])

    def test_non_author_cannot_save(self):
        own = self.env['note.note'].with_user(self.plain).create({'memo': '<p>x</p>'})
        with self.assertRaises(AccessError):
            self._page(self.plain).save_page(own.id, 'x', HTML)

    def test_author_cannot_save_on_others_note(self):
        with self.assertRaises(AccessError):
            self._page(self.author2).save_page(self.note.id, 'x', HTML)

    def test_read_follows_note(self):
        pid = self._page(self.author).save_page(self.note.id, 'x', HTML)
        self.assertFalse(self._page(self.plain).load_page(pid), '看不到筆記就看不到互動頁')
        self.assertTrue(self._page(self.manager).load_page(pid))
        self.note.write({'note_type': 'meeting', 'meeting_visibility': 'public'})
        data = self._page(self.plain).load_page(pid)
        self.assertTrue(data, '公開的會議記錄，同仁看得到')
        self.assertFalse(data['can_edit'])

    def test_no_direct_model_access(self):
        self._page(self.author).save_page(self.note.id, 'x', HTML)
        for user in (self.author, self.plain, self.manager):
            with self.assertRaises(AccessError):
                self._page(user).search_read([], ['html'])

    def test_replace_only_on_same_note(self):
        pid = self._page(self.author).save_page(self.note.id, 'x', HTML)
        self.assertEqual(
            self._page(self.author).save_page(self.note.id, '新版', HTML + '<!-- 2 -->', pid), pid)
        self.assertEqual(self._page(self.author).load_page(pid)['name'], '新版')
        own = self.env['note.note'].with_user(self.author2).create({'memo': '<p>x</p>'})
        with self.assertRaises(AccessError):
            self._page(self.author2).save_page(own.id, '盜改', HTML, pid)
        self.assertEqual(self._page(self.author).load_page(pid)['name'], '新版')

    def test_rejects_empty_and_oversized(self):
        for html in ('', '   ', False, 'x' * (5 * 1024 * 1024 + 1)):
            with self.assertRaises(UserError):
                self._page(self.author).save_page(self.note.id, 'x', html)

    def test_missing_and_deleted(self):
        pid = self._page(self.author).save_page(self.note.id, 'x', HTML)
        self.note.unlink()
        self.assertFalse(self._page(self.author).load_page(pid))
        self.assertFalse(self._page(self.author).load_page(False))

    def test_marker_survives_memo_sanitize(self):
        self.note.memo = ('<div data-embedded="interactivePage" data-oe-protected="true" '
                          'data-embedded-props=\'{"pageId": 7}\'></div>')
        self.assertIn('data-embedded="interactivePage"', str(self.note.memo))
        self.assertIn('pageId', str(self.note.memo))


# 頁面把各項結果換算成高度回報給外層，tour 只看 iframe 高度就知道隔離有沒有生效
# （sandbox 的 iframe 內容外層讀不到）：全部守住＝777，有任何一項失守就不是。
PROBE = """<!DOCTYPE html><html><head><title>probe</title></head><body style="margin:0">
<div id="b" style="height:300px"></div>
<script>
(async () => {
  let leak = 0;
  try { parent.document.body; leak += 1; } catch (e) {}
  try { document.cookie; leak += 2; } catch (e) {}
  try { localStorage.length; leak += 4; } catch (e) {}
  try { await fetch(ORIGIN + "/web/login", {mode: "no-cors"}); leak += 8; } catch (e) {}
  await new Promise((done) => {
    const img = new Image();
    img.onload = () => { leak += 16; done(); };
    img.onerror = done;
    img.src = ORIGIN + "/web/static/img/logo2.png";
  });
  document.getElementById("b").style.height = (leak ? 400 + leak : 777) + "px";
})();
</script></body></html>"""


@tagged('post_install', '-at_install')
class TestInteractivePageTour(HttpCase):

    def _note(self, memo='<p>互動頁測試</p>'):
        return self.env['note.note'].create({
            'memo': memo, 'note_type': 'meeting', 'user_id': self.env.ref('base.user_admin').id})

    def _embed(self, note, html):
        pid = self.env['note.interactive.page'].save_page(note.id, '隔離測試', html)
        note.memo = ('<p>前文</p><div data-embedded="interactivePage" data-oe-protected="true" '
                     'contenteditable="false" data-embedded-props=\'{"pageId": %d}\'></div>'
                     '<p>後文</p>' % pid)
        return pid

    def _url(self, note):
        return f'/odoo/action-dobtor_meeting_minutes.action_meeting_minutes/{note.id}'

    def _probe(self):
        return PROBE.replace('ORIGIN', '"%s"' % self.base_url())

    def test_tour_runs_isolated(self):
        note = self._note()
        self._embed(note, self._probe())
        self.start_tour(self._url(note), 'dobtor_interactive_page_run_tour', login='admin')

    def test_tour_readonly_viewer(self):
        viewer = new_test_user(
            self.env, 'ip_viewer', groups='base.group_user,dobtor_mail_activity.group_activity_user')
        note = self._note()
        note.meeting_visibility = 'public'
        self._embed(note, self._probe())
        self.start_tour(self._url(note), 'dobtor_interactive_page_readonly_tour', login=viewer.login)

    def test_tour_navigated_away_is_stopped(self):
        note = self._note()
        self._embed(note, '<body><script>location.href = "%s/web/login";</script></body>' % self.base_url())
        self.start_tour(self._url(note), 'dobtor_interactive_page_blocked_tour', login='admin')

    def test_tour_insert_from_powerbox(self):
        note = self._note()
        self.start_tour(self._url(note), 'dobtor_interactive_page_insert_tour', login='admin', timeout=90)
        page = self.env['note.interactive.page'].search([('note_id', '=', note.id)])
        self.assertEqual(len(page), 1)
        self.assertEqual(page.name, 'demo')
        self.assertIn('<script>', page.html)
        self.assertIn('data-embedded="interactivePage"', str(note.memo))
        self.assertIn('%d' % page.id, str(note.memo))
        self.assertNotIn('<script', str(note.memo))
        self.assertNotIn('<iframe', str(note.memo))
