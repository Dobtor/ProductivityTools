# -*- coding: utf-8 -*-
"""案由改用永然的代碼表（代碼.pdf，2026-12-23）：15 個大類、69 個細部案由。大類是可以維護的記錄（代碼、名稱、順序）。

- 原本的 19 筆保留記錄改名、換大類：已用這些案由的諮詢與案件不受影響。客戶改過名稱的不動。
- 代碼表新增的案由由資料檔補建（只建還沒有的）。
- 範本跟著改名；「陪同簽約與其他」改成不分案由的通用範本；代碼表沒有的「交換」「剩餘財產分配」停用。
"""
import json

from lxml import etree

from odoo import SUPERUSER_ID, api
from odoo.tools import file_open
from odoo.tools.convert import xml_import

MODULE = 'dobtor_land_administration_agent'
# xmlid: (原名, 新名, 大類的 xmlid, 順序, 啟用)
TYPES = {
    'case_type_sale': ('買賣', '一般買賣', 'case_category_a', 10, True),
    'case_type_gift': ('贈與', '一般贈與', 'case_category_b', 10, True),
    'case_type_inheritance': ('繼承', '一般繼承', 'case_category_c', 10, True),
    'case_type_exchange': ('交換', '交換', 'case_category_z', 110, False),
    'case_type_trust': ('信託', '自益信託', 'case_category_e', 10, True),
    'case_type_mediation': ('調解移轉', '和解移轉', 'case_category_g', 50, True),
    'case_type_judgment': ('判決移轉', '判決移轉', 'case_category_g', 40, True),
    'case_type_matrimonial': ('剩餘財產分配', '剩餘財產分配', 'case_category_z', 120, False),
    'case_type_mortgage_create': ('抵押權設定', '抵押權設定', 'case_category_f', 10, True),
    'case_type_mortgage_cancel': ('抵押權塗銷', '抵押權塗銷', 'case_category_f', 20, True),
    'case_type_caution': ('預告登記', '預告登記', 'case_category_l', 10, True),
    'case_type_partition': ('共有物分割', '共有物分割', 'case_category_g', 10, True),
    'case_type_merge_split': ('土地建物合併分割', '土地分割', 'case_category_j', 10, True),
    'case_type_survey': ('鑑界', '鑑界', 'case_category_j', 30, True),
    'case_type_first_registration': ('建物保存登記', '建物第一次登記', 'case_category_k', 10, True),
    'case_type_deed_reissue': ('書狀補發換發', '書狀補給', 'case_category_l', 40, True),
    'case_type_name_address': ('姓名住所變更', '姓名變更', 'case_category_l', 50, True),
    'case_type_tax_report': ('稅務與實價申報', '房地合一稅', 'case_category_h', 30, True),
    'case_type_other': ('陪同簽約與其他', '其他業務', 'case_category_z', 10, True),
}
# xmlid: (原名, 新名)
TEMPLATES = {
    'project_template_mediation': ('調解移轉（標準）', '和解移轉（標準）'),
    'project_template_merge_split': ('土地建物合併分割（標準）', '土地分割、合併（標準）'),
    'project_template_first_registration': ('建物保存登記（標準）', '建物第一次登記（標準）'),
    'project_template_deed_reissue': ('書狀補發換發（標準）', '書狀補給（標準）'),
    'project_template_name_address': ('姓名住所變更（標準）', '姓名變更（標準）'),
    'project_template_tax_report': ('稅務與實價申報（標準）', '不動產稅務申報（標準）'),
    'project_template_other': ('陪同簽約與其他（標準）', '通用（確認、辦理、回報）'),
}
RETIRED_TEMPLATES = ('project_template_exchange', 'project_template_matrimonial')


def _rename(cr, table, record_id, old, new):
    """名稱還是原本的才改。可翻譯的欄位（jsonb）要每個語言都還是原名，改的時候所有語言一起改。"""
    cr.execute('SELECT name FROM "%s" WHERE id = %%s' % table, [record_id])
    row = cr.fetchone()
    if not row or not row[0]:
        return False
    names = row[0]
    if isinstance(names, dict):
        if any(value != old for value in names.values()):
            return False
        value = json.dumps({lang: new for lang in names})
    elif names != old:
        return False
    else:
        value = new
    cr.execute('UPDATE "%s" SET name = %%s WHERE id = %%s' % table, [value, record_id])
    return True


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Type = env['dobtor.project.type'].with_context(active_test=False)
    # 大類與新的案由：只建還沒有的，已經存在（或客戶刪掉的舊資料）不碰
    known = set(env['ir.model.data'].search([
        ('module', '=', MODULE), ('model', 'in', ('dobtor.project.type', 'dobtor.project.type.category'))]).mapped('name'))
    with file_open('%s/data/case_types.xml' % MODULE, 'rb') as data_file:
        tree = etree.parse(data_file)
    for record in tree.getroot().findall('record'):
        if record.get('id') in known:
            record.getparent().remove(record)
    if tree.getroot().findall('record'):
        xml_import(env, MODULE, {}, mode='init', noupdate=True).parse(tree.getroot())
    for xmlid, (old, new, category, sequence, active) in TYPES.items():
        record = env.ref('%s.%s' % (MODULE, xmlid), raise_if_not_found=False)
        if record and _rename(cr, 'dobtor_project_type', record.id, old, new):
            vals = {'sequence': sequence}
            category_record = env.ref('%s.%s' % (MODULE, category), raise_if_not_found=False)
            if category_record:
                vals['category_id'] = category_record.id
            if not active:
                vals['active'] = False
            record.with_context(active_test=False).write(vals)
    Type.invalidate_model()
    # 共用模組升級時由舊的文字分類建出的大類（例如「依法移轉」）：已經沒有案由使用就刪除
    data_categories = env['ir.model.data'].search([
        ('model', '=', 'dobtor.project.type.category')]).mapped('res_id')
    leftovers = env['dobtor.project.type.category'].with_context(active_test=False).search([
        ('id', 'not in', data_categories)])
    used = Type.search([('category_id', 'in', leftovers.ids)]).category_id
    (leftovers - used).unlink()
    for xmlid, (old, new) in TEMPLATES.items():
        template = env.ref('%s.%s' % (MODULE, xmlid), raise_if_not_found=False)
        if template and _rename(cr, 'dobtor_project_template', template.id, old, new) and xmlid == 'project_template_other':
            template.invalidate_recordset()
            if template.project_type_id == env.ref(MODULE + '.case_type_other', raise_if_not_found=False):
                template.project_type_id = False
    for xmlid in RETIRED_TEMPLATES:
        template = env.ref('%s.%s' % (MODULE, xmlid), raise_if_not_found=False)
        project_type = template and template.project_type_id
        if template and template.active and project_type and not project_type.active:
            template.active = False
