"""doc_editor 不可改寫 CustomerPortal 通用的 _document_check_access。

☠️ 2026-11-30 admin.dobtor.com：doc_editor 覆寫了 `_document_check_access` 並且
「有 access_token 也一律拒絕」。所有 portal controller 繼承同一個 CustomerPortal，
於是整台的分享連結（會議記錄、報價單、發票…）未登入訪客都被導去登入頁。
"""
from odoo.addons.dobtor_doc_editor.controllers.portal import DobtorDocPortal
from odoo.addons.portal.controllers.portal import CustomerPortal
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'dobtor_doc_editor')
class TestPortalGenericAccess(TransactionCase):

    def test_generic_check_not_overridden(self):
        self.assertIs(
            DobtorDocPortal._document_check_access, CustomerPortal._document_check_access,
            'doc_editor 覆寫了通用的 _document_check_access：會讓整台的 access_token 分享連結失效',
        )

    def test_doc_editor_has_private_check(self):
        self.assertTrue(callable(getattr(DobtorDocPortal, '_doc_check_access', None)))
