# -*- coding: utf-8 -*-

from lxml import etree

from odoo.tests.common import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestCardMode(TransactionCase):
    """公司設定切換標準／精簡卡片；兩張看板共用控制器與其他模組加上的欄位。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login='card_mode_user', groups='base.group_user', email='card@example.com')
        cls.standard = cls.env.ref('dobtor_mail_activity.mail_activity_view_kanban_schedule')
        cls.compact = cls.env.ref('dobtor_mail_activity.mail_activity_view_kanban_compact')

    def _arch(self, view, company=None):
        Activity = self.env['mail.activity'].with_user(self.user)
        if company:
            Activity = Activity.with_context(allowed_company_ids=company.ids)
        return etree.fromstring(Activity.get_view(view.id, 'kanban')['arch'])

    def _is_compact(self, arch):
        return bool(arch.xpath("//div[contains(@t-attf-class, 'o_activity_compact_card')]"))

    def test_default_is_standard(self):
        self.assertEqual(self.env['res.company'].create({'name': 'New'}).dobtor_activity_card_mode, 'standard')
        self.assertFalse(self._is_compact(self._arch(self.standard)))

    def test_company_setting_switches_the_board(self):
        before = etree.tostring(self._arch(self.standard))
        self.env.company.dobtor_activity_card_mode = 'compact'
        self.assertTrue(self._is_compact(self._arch(self.standard)))
        # 切回來要與原本一字不差（快取鍵分開）
        self.env.company.dobtor_activity_card_mode = 'standard'
        self.assertEqual(etree.tostring(self._arch(self.standard)), before)

    def test_setting_is_per_company(self):
        other = self.env['res.company'].create({'name': 'Compact Co', 'dobtor_activity_card_mode': 'compact'})
        self.user.company_ids |= other
        self.assertTrue(self._is_compact(self._arch(self.standard, other)))
        self.assertFalse(self._is_compact(self._arch(self.standard, self.env.company)))

    def test_other_boards_do_not_change(self):
        created = self.env.ref('dobtor_mail_activity.mail_activity_view_kanban_created')
        self.env.company.dobtor_activity_card_mode = 'compact'
        self.assertFalse(self._is_compact(self._arch(created)))

    def test_compact_shares_controller_and_fields(self):
        standard, compact = self._arch(self.standard), self._arch(self.compact)
        self.assertTrue(self._is_compact(compact), "a menu can pin the compact board whatever the setting")
        for attribute in ('js_class', 'default_group_by', 'default_order', 'records_draggable'):
            self.assertEqual(compact.get(attribute), standard.get(attribute))
        self.assertEqual(len(compact.xpath("//progressbar")), 1)
        # 標準看板上的欄位（含其他模組加的）精簡版都有
        names = [{f.get('name') for f in arch.xpath("/kanban/field")} for arch in (standard, compact)]
        self.assertFalse(names[0] - names[1])
        buttons = {b.get('name') for b in compact.xpath("//button")}
        self.assertEqual(buttons, {'action_done_wizard', 'action_postpone_wizard', 'action_claim_activity'})

    def test_settings_page(self):
        settings = self.env['res.config.settings'].create({'dobtor_activity_card_mode': 'compact'})
        settings.execute()
        self.assertEqual(self.env.company.dobtor_activity_card_mode, 'compact')
