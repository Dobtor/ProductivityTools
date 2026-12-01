# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestMeetingCustomerCompanies(TransactionCase):
    """會議記錄「客戶公司」：與會者往上取所屬公司，排除自己公司與內部使用者。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        P = cls.env['res.partner']
        cls.acme = P.create({'name': 'ACME 客戶', 'is_company': True})
        cls.acme_a = P.create({'name': 'ACME 甲', 'parent_id': cls.acme.id})
        cls.acme_b = P.create({'name': 'ACME 乙', 'parent_id': cls.acme.id})
        cls.beta = P.create({'name': 'Beta 客戶', 'is_company': True})
        cls.beta_a = P.create({'name': 'Beta 甲', 'parent_id': cls.beta.id})
        cls.person = P.create({'name': '個人客戶'})
        cls.colleague = P.create({'name': '自家同事', 'parent_id': cls.env.company.partner_id.id})
        cls.internal = cls.env['res.users'].create({
            'name': '內部使用者', 'login': 'mm_cust_internal',
            'groups_id': [(6, 0, [cls.env.ref('base.group_user').id])],
        })

    def _meeting(self, partners):
        event = self.env['calendar.event'].create({
            'name': '會議', 'start': '2026-12-01 02:00:00', 'stop': '2026-12-01 03:00:00',
            'partner_ids': [(6, 0, partners.ids)],
        })
        return self.env['note.note'].create({
            'memo': '<p>m</p>', 'note_type': 'meeting',
            'calendar_event_ids': [(6, 0, event.ids)],
        })

    def test_companies_deduplicated_and_own_excluded(self):
        note = self._meeting(self.acme_a | self.acme_b | self.beta_a | self.colleague
                             | self.internal.partner_id | self.env.company.partner_id)
        self.assertEqual(note.customer_partner_ids, self.acme | self.beta)

    def test_individual_counts_as_customer(self):
        note = self._meeting(self.person)
        self.assertEqual(note.customer_partner_ids, self.person)

    def test_recomputed_when_attendees_change(self):
        note = self._meeting(self.acme_a)
        note.calendar_event_ids.partner_ids = [(4, self.beta_a.id)]
        self.assertEqual(note.customer_partner_ids, self.acme | self.beta)

    def test_personal_note_has_no_customers(self):
        note = self.env['note.note'].create({'memo': '<p>n</p>'})
        self.assertFalse(note.customer_partner_ids)
