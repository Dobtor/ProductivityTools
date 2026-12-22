# -*- coding: utf-8 -*-

# 到訪紀錄的自訂欄位。name 是儲存值的鍵，之後不可更改。
VISIT_PROPERTIES = [
    {'name': 'land_consult_channel', 'string': '諮詢方式', 'type': 'selection', 'default': False,
     'selection': [['office', '到所'], ['phone', '電話'], ['line', 'LINE'], ['website', '官網']]},
    {'name': 'land_consult_result', 'string': '晤談結果', 'type': 'selection', 'default': False,
     'selection': [['free', '免費'], ['paid', '收談話費'], ['engaged', '當場簽委任'], ['other', '其他']]},
    {'name': 'land_meeting_room', 'string': '會議室', 'type': 'char', 'default': ''},
    {'name': 'land_party_count', 'string': '當事人人數', 'type': 'integer', 'default': 0},
]

# 原生階段：只處理沒有任何記錄在用的，使用中的保留給人工處理
NATIVE_LEAD_STAGES = ['crm.stage_lead1', 'crm.stage_lead2', 'crm.stage_lead3', 'crm.stage_lead4']
NATIVE_PROJECT_STAGES = [
    'project.project_project_stage_0', 'project.project_project_stage_1',
    'project.project_project_stage_2', 'project.project_project_stage_3']
# 太貴了、人力或技術不足、庫存不足：封存，用過的諮詢仍保留原因，需要時可在設定取消封存
NATIVE_LOST_REASONS = ['crm.lost_reason_1', 'crm.lost_reason_2', 'crm.lost_reason_3']


def _unused_stages(env, model, xmlids):
    stages = [env.ref(xmlid, raise_if_not_found=False) for xmlid in xmlids]
    Model = env[model].with_context(active_test=False)
    return [stage for stage in stages if stage and not Model.search_count([('stage_id', '=', stage.id)], limit=1)]


def archive_native_lost_reasons(env):
    for xmlid in NATIVE_LOST_REASONS:
        reason = env.ref(xmlid, raise_if_not_found=False)
        if reason:
            reason.active = False


def setup_numbering_and_accounting(env):
    """卷號預建 24 個月的子序號；已有會計科目表的公司建收費與零用金的預設（只建一次）。"""
    env['ir.sequence']._land_cron_extend()
    env['res.company'].search([])._land_setup_accounting()
    # 工時模組早就替案件建好的分析帳戶，名稱補上卷號
    env['project.project'].search([('project_ref', '!=', False)])._land_name_analytic_accounts()


def post_init_hook(env):
    archive_native_lost_reasons(env)
    setup_numbering_and_accounting(env)
    for stage in _unused_stages(env, 'crm.lead', NATIVE_LEAD_STAGES):
        stage.unlink()
    # 專案階段用封存，不可刪除：原生資料檔沒有 forcecreate="0"，刪掉的話專案模組一升級就會再建回來
    for stage in _unused_stages(env, 'project.project', NATIVE_PROJECT_STAGES):
        stage.active = False
    # 團隊已有自訂欄位時不覆蓋
    for team in env['crm.team'].with_context(active_test=False).search([]):
        if not team.lead_properties_definition:
            team.lead_properties_definition = VISIT_PROPERTIES
