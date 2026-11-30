"""案例檔的角色碼都要是 cases/README.md 列出的角色（說明庫 role_logins 只對應這幾個）。

★ 2026-12：small_diff_one_click_settle 等 5 個案例寫 finance_manager，說明庫情境沒有這個角色，
執行時「找不到角色 finance_」。沖帳單過帳要沖帳主管、關帳要關帳主管 → 改用 acct_manager。

執行：cd tools/knowledge && python3 -m unittest discover -s tests -v
"""
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(HERE, 'cases', 'finance_tw_2026_11.json')
README = os.path.join(HERE, 'cases', 'README.md')


def documented_roles():
    for line in open(README, encoding='utf-8'):
        if line.startswith('- **角色帳號**'):
            return set(re.findall(r'`([a-z_0-9]+)`', line.split('。')[0]))
    raise AssertionError('README 找不到「角色帳號」那一行')


def used_roles(case):
    yield 'role', case.get('role')
    for i, w in enumerate(case.get('when') or []):
        yield 'when[%d]' % i, w.get('as_role')
    for i, g in enumerate(case.get('given') or []):
        for v in g.get('via') or []:
            yield 'given[%d]' % i, v.get('as_role')


class TestCaseRoles(unittest.TestCase):
    def test_roles_are_documented(self):
        allowed = documented_roles()
        self.assertIn('acct_manager', allowed)
        bad = []
        for case in json.load(open(CASES, encoding='utf-8'))['cases']:
            for where, role in used_roles(case):
                if role and role not in allowed:
                    bad.append('%s %s：%s' % (case['code'], where, role))
        self.assertEqual(bad, [], '案例用了 README 沒列的角色')

    def test_small_diff_settle_runs_as_offset_manager_role(self):
        """when 有沖帳單過帳（只有沖帳主管能過帳）：角色要是 acct_manager，不能是只有作業群組的 accountant。"""
        case = next(c for c in json.load(open(CASES, encoding='utf-8'))['cases']
                    if c['code'] == 'small_diff_one_click_settle')
        self.assertEqual(case['role'], 'acct_manager')


if __name__ == '__main__':
    unittest.main()
