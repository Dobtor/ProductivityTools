# -*- coding: utf-8 -*-
"""舊系統差異分析第 1、2 階段＋原生收費設定。

- 卷號序號預建 24 個月；建收費與零用金的預設科目、日記帳、支票收款方式、「預收零用金」服務項目。
- 既有案件：委任日期取立案日、接案人取建立的人（新欄位的預設值是升級當下，不對）。
- 已在「結案」「歸檔」的案件，結案日期取最後一次改階段的日期。
"""
from odoo import SUPERUSER_ID, api

MODULE = 'dobtor_land_administration_agent'


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.dobtor_land_administration_agent.hooks import setup_numbering_and_accounting
    setup_numbering_and_accounting(env)
    cr.execute("""UPDATE project_project SET date_engaged = (create_date AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei')::date,
                                             intake_user_id = create_uid""")
    stages = [env.ref('%s.%s' % (MODULE, name), raise_if_not_found=False) for name in ('case_stage_closed', 'case_stage_archived')]
    stage_ids = [stage.id for stage in stages if stage]
    if stage_ids:
        cr.execute("""
            UPDATE project_project p SET land_date_closed = (COALESCE(t.changed, p.write_date) AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Taipei')::date
              FROM (SELECT p2.id, (SELECT max(m.date) FROM mail_message m
                                     JOIN mail_tracking_value v ON v.mail_message_id = m.id
                                     JOIN ir_model_fields f ON f.id = v.field_id AND f.name = 'stage_id'
                                    WHERE m.model = 'project.project' AND m.res_id = p2.id) AS changed
                      FROM project_project p2) t
             WHERE t.id = p.id AND p.stage_id IN %s AND p.land_date_closed IS NULL""", [tuple(stage_ids)])
