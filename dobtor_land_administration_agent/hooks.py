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

# 原生階段：只移除沒有任何記錄在用的，使用中的保留給人工處理
NATIVE_STAGES = [
    ('crm.lead', 'crm.stage_lead1'), ('crm.lead', 'crm.stage_lead2'),
    ('crm.lead', 'crm.stage_lead3'), ('crm.lead', 'crm.stage_lead4'),
    ('project.project', 'project.project_project_stage_0'), ('project.project', 'project.project_project_stage_1'),
    ('project.project', 'project.project_project_stage_2'), ('project.project', 'project.project_project_stage_3'),
]


def post_init_hook(env):
    for model, xmlid in NATIVE_STAGES:
        stage = env.ref(xmlid, raise_if_not_found=False)
        if stage and not env[model].with_context(active_test=False).search_count([('stage_id', '=', stage.id)], limit=1):
            stage.unlink()
    # 團隊已有自訂欄位時不覆蓋
    for team in env['crm.team'].with_context(active_test=False).search([]):
        if not team.lead_properties_definition:
            team.lead_properties_definition = VISIT_PROPERTIES
