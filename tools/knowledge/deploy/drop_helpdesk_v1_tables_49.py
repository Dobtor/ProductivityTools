"""實例 49 Dobtor18-Prod_admin（admin.dobtor.com）：刪除議題 v1 殘留的資料表（2026-12-04）。

v2 升級後 v1 模型定義已移除，但資料表還在（工單 0 筆、回覆 0 筆、權益 0 筆；
階段、舊工單類型、類別設定是 v2 不用的 v1 設定資料）。v2 仍在用的表不在清單內。

  1. 確認：實例名稱、核心是 v2、每張表存在、v1 模型已不在 ir_model、工單／回覆／權益 0 筆
  2. 備份：容器內 pg_dump 這些表到 /var/lib/odoo/helpdesk_v1_tables_20261204.sql（主機 data_dir）
  3. 同一交易 DROP TABLE … CASCADE（CASCADE 只會移除其他表指向它們的外鍵約束，不會刪其他表）
  4. 驗證：表已不存在、v2 的表都還在、登入頁 200
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import deploy_meeting_minutes_49 as base  # noqa: E402
from deploy_meeting_minutes_49 import ro, login_ok  # noqa: E402

V1_TABLES = [
    # 模型
    'dobtor_helpdesk_ticket', 'dobtor_helpdesk_ticket_reply', 'dobtor_helpdesk_ticket_type',
    'dobtor_helpdesk_stage', 'dobtor_helpdesk_tag', 'dobtor_helpdesk_category_setting',
    'dobtor_helpdesk_category_state', 'dobtor_helpdesk_entitlement', 'dobtor_helpdesk_entitlement_usage',
    'dobtor_helpdesk_service_term', 'dobtor_helpdesk_merge_wizard', 'dobtor_helpdesk_message_ticket_wizard',
    # 關聯表
    'dobtor_helpdesk_entitlement_sla_rel', 'dobtor_helpdesk_term_sla_rel', 'dobtor_helpdesk_term_type_rel',
    'dobtor_helpdesk_ticket_allowed_partner_rel', 'dobtor_helpdesk_ticket_channel_rel',
    'dobtor_helpdesk_ticket_source_message_rel', 'helpdesk_ticket_tag_rel', 'helpdesk_stage_team_rel',
    'helpdesk_sla_tag_rel', 'dobtor_helpdesk_assign_rule_tag_rel', 'dobtor_helpdesk_reply_attachment_rel',
    'dobtor_helpdesk_merge_wizard_dobtor_helpdesk_ticket_rel', 'dobtor_helpdesk_msg_wizard_message_rel',
    'dobtor_helpdesk_split_wizard_reply_rel', 'dobtor_helpdesk_split_wizard_message_rel',
    'dobtor_helpdesk_split_wizard_attachment_rel', 'dobtor_helpdesk_reply_wizard_attachment_rel',
    'dobtor_helpdesk_reply_wizard_meeting_rel',
]
# v2 仍在用：絕不能刪
V2_TABLES = [
    'dobtor_helpdesk_team', 'dobtor_helpdesk_type', 'dobtor_helpdesk_sla', 'dobtor_helpdesk_sla_status',
    'dobtor_helpdesk_sla_type_rel', 'dobtor_helpdesk_sla_partner_rel', 'dobtor_helpdesk_close_code',
    'dobtor_helpdesk_resolution_code', 'dobtor_helpdesk_state_config', 'dobtor_helpdesk_substate',
    'dobtor_helpdesk_wait_rule', 'dobtor_helpdesk_state_log', 'dobtor_helpdesk_assign_rule',
    'dobtor_helpdesk_assign_rule_type_rel', 'dobtor_helpdesk_assign_rule_partner_rel',
    'dobtor_helpdesk_assign_rule_user_rel', 'helpdesk_team_user_rel', 'dobtor_helpdesk_activity_allowed_partner_rel',
    'dobtor_helpdesk_reply_wizard', 'dobtor_helpdesk_split_wizard', 'dobtor_helpdesk_attach_wizard',
    'dobtor_helpdesk_scope_wizard', 'dobtor_helpdesk_reply_wizard_ir_attachment_rel',
    'dobtor_helpdesk_reply_wizard_res_partner_rel', 'dobtor_helpdesk_split_wizard_mail_message_rel',
    'dobtor_helpdesk_attach_wizard_mail_message_rel',
]
DUMP = '/var/lib/odoo/helpdesk_v1_tables_20261204.sql'
MUST_BE_EMPTY = ['dobtor_helpdesk_ticket', 'dobtor_helpdesk_ticket_reply', 'dobtor_helpdesk_entitlement',
                 'dobtor_helpdesk_entitlement_usage']
V1_MODELS = ['dobtor.helpdesk.ticket', 'dobtor.helpdesk.ticket.reply', 'dobtor.helpdesk.ticket.type',
             'dobtor.helpdesk.stage', 'dobtor.helpdesk.tag', 'dobtor.helpdesk.category.setting',
             'dobtor.helpdesk.category.state', 'dobtor.helpdesk.entitlement', 'dobtor.helpdesk.entitlement.usage',
             'dobtor.helpdesk.service.term', 'dobtor.helpdesk.merge.wizard', 'dobtor.helpdesk.message.ticket.wizard']

PY = r'''
import configparser, os, subprocess, sys, psycopg2
MODE = sys.argv[1]
V1 = V1_LIST; V2 = V2_LIST; EMPTY = EMPTY_LIST; MODELS = MODELS_LIST; DUMP = DUMP_PATH
c = configparser.ConfigParser(); c.read("/etc/odoo/odoo.conf"); o = c["options"]
params = dict(host=o.get("db_host"), port=o.get("db_port") or 5432, user=o.get("db_user"),
              password=o.get("db_password"), dbname="Dobtor18_admin")
cn = psycopg2.connect(**params); cr = cn.cursor()
def exists(t):
    cr.execute("SELECT to_regclass(%s)", (t,)); return bool(cr.fetchone()[0])
cr.execute("SELECT latest_version FROM ir_module_module WHERE name='dobtor_helpdesk'"); print("CORE", cr.fetchone()[0])
cr.execute("SELECT model FROM ir_model WHERE model IN %s", (tuple(MODELS),)); print("V1_IR_MODEL", [r[0] for r in cr.fetchall()])
present = [t for t in V1 if exists(t)]
print("V1_PRESENT", len(present), "of", len(V1))
for t in EMPTY:
    if exists(t):
        cr.execute('SELECT count(*) FROM "%s"' % t); print("COUNT", t, cr.fetchone()[0])
print("V2_MISSING", [t for t in V2 if not exists(t)])
if MODE == "check":
    sys.exit(0)
if MODE == "drop":
    env = dict(os.environ, PGPASSWORD=params["password"])
    args = ["pg_dump", "-h", params["host"], "-p", str(params["port"]), "-U", params["user"], "-d", params["dbname"], "-f", DUMP]
    for t in present:
        args += ["-t", t]
    r = subprocess.run(args, env=env, capture_output=True, text=True)
    if r.returncode != 0:
        print("DUMP_FAILED", r.stderr[:500]); sys.exit(1)
    print("DUMP_OK", DUMP, os.path.getsize(DUMP))
    for t in present:
        cr.execute('DROP TABLE IF EXISTS "%s" CASCADE' % t)
    cn.commit()
    print("DROPPED", len(present))
    print("V1_LEFT", [t for t in V1 if exists(t)])
    print("V2_MISSING_AFTER", [t for t in V2 if not exists(t)])
'''.replace('V1_LIST', repr(V1_TABLES)).replace('V2_LIST', repr(V2_TABLES)).replace(
    'EMPTY_LIST', repr(MUST_BE_EMPTY)).replace('MODELS_LIST', repr(V1_MODELS)).replace('DUMP_PATH', repr(DUMP))


def run(mode):
    out = subprocess.run(base.SSH + ['docker', 'exec', '-i', base.CONTAINER, 'python3', '-', mode],
                         input=PY, capture_output=True, text=True, timeout=600)
    text = (out.stdout + out.stderr).strip()
    print(text)
    return text


def main():
    base.step(1, '確認目標')
    inst = ro('infrastructure.instance', 'read', [base.INSTANCE], fields=['display_name'])[0]
    assert inst['display_name'] == base.INSTANCE_NAME, inst
    assert not set(V1_TABLES) & set(V2_TABLES), '清單重疊，停止'
    out = run('check')
    assert 'CORE 18.0.3.0.1' in out, '核心不是 v2 18.0.3.0.1，停止'
    assert 'V1_IR_MODEL []' in out, 'v1 模型還在 ir_model，停止'
    assert 'V2_MISSING []' in out, 'v2 的表有缺，停止'
    for line in out.splitlines():
        if line.startswith('COUNT') and not line.endswith(' 0'):
            raise SystemExit(f'有資料：{line}，停止')

    base.step(2, '備份並刪除 v1 資料表（同一交易）')
    out = run('drop')
    if 'DROPPED' not in out:
        raise SystemExit('沒有刪除（看上面輸出）')

    base.step(3, '驗證')
    ok = 'V1_LEFT []' in out and 'V2_MISSING_AFTER []' in out
    print('  登入頁 200：', login_ok())
    print('\n結果：', f'✅ v1 資料表已刪除（備份 {DUMP}）' if ok else '⚠ 看上面輸出')


if __name__ == '__main__':
    main()
