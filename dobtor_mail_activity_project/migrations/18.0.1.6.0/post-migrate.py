# -*- coding: utf-8 -*-
"""專案類型的分類從文字欄位改成可維護的分類表：原本的文字各建一筆分類，類型改為指向它。"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT 1 FROM information_schema.columns "
               "WHERE table_name = 'dobtor_project_type' AND column_name = 'group_name'")
    if not cr.fetchone():
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Category = env['dobtor.project.type.category'].with_context(active_test=False)
    cr.execute("SELECT id, trim(group_name) FROM dobtor_project_type "
               "WHERE trim(coalesce(group_name, '')) != '' AND category_id IS NULL ORDER BY id")
    rows = cr.fetchall()
    categories = {}
    for index, name in enumerate(dict.fromkeys(name for _id, name in rows)):
        categories[name] = Category.search([('name', '=', name)], limit=1) or Category.create(
            {'name': name, 'sequence': (index + 1) * 10})
    for type_id, name in rows:
        cr.execute('UPDATE dobtor_project_type SET category_id = %s, category_sequence = %s WHERE id = %s',
                   [categories[name].id, categories[name].sequence, type_id])
    env['dobtor.project.type'].invalidate_model()
    env['project.project'].invalidate_model()
    cr.execute("""UPDATE project_project p SET project_type_category_id = t.category_id
                  FROM dobtor_project_type t WHERE p.project_type_id = t.id""")
    # 舊的文字欄位已由分類取代
    cr.execute('ALTER TABLE dobtor_project_type DROP COLUMN group_name')
