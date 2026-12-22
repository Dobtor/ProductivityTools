# -*- coding: utf-8 -*-
"""安裝與升級：不覆蓋客戶的修改、刪掉的不會長回來、原生階段的處理、其他模組沒有地政內容。"""
import os

from odoo import Command
from odoo.modules.module import get_manifest, get_module_path
from odoo.tests.common import TransactionCase, new_test_user, tagged
from odoo.tools import convert_file

from ..hooks import NATIVE_LEAD_STAGES, NATIVE_LOST_REASONS, NATIVE_PROJECT_STAGES, VISIT_PROPERTIES, post_init_hook

MODULE = 'dobtor_land_administration_agent'


@tagged('post_install', '-at_install')
class TestInstall(TransactionCase):

    def _upgrade(self, module=MODULE, files=None):
        """以升級模式重新載入資料檔。"""
        files = files or [name for name in get_manifest(module)['data'] if name.startswith('data/')]
        for name in files:
            convert_file(self.env, module, name, {}, mode='update', noupdate=False)
        self.env.flush_all()
        self.env.invalidate_all()

    def _ref(self, name):
        return self.env.ref('%s.%s' % (MODULE, name), raise_if_not_found=False)

    def test_upgrade_keeps_customer_changes(self):
        template, plan = self._ref('project_template_sale'), self._ref('step_plan_sale_2')
        template.write({'name': '本所買賣', 'line_ids': [Command.delete(template.line_ids[-1].id)]})
        plan.write({'duration_days': 15, 'template_ids': [Command.create({
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id, 'summary': '本所加的待辦'})]})
        self._ref('case_type_sale').name = '不動產買賣'
        self._ref('service_01').list_price = 2500
        self._ref('case_stage_paused').name = '暫緩'
        lines, todos = len(template.line_ids), len(plan.template_ids)
        self._upgrade()
        self.assertEqual((template.name, len(template.line_ids)), ('本所買賣', lines))
        self.assertEqual((plan.duration_days, len(plan.template_ids)), (15, todos))
        self.assertEqual(self._ref('case_type_sale').name, '不動產買賣')
        self.assertEqual(self._ref('service_01').list_price, 2500)
        self.assertEqual(self._ref('case_stage_paused').name, '暫緩')

    def test_upgrade_does_not_bring_back_deleted_records(self):
        names = ('project_template_survey', 'case_type_survey', 'party_role_22', 'lost_reason_01', 'source_06',
                 'service_20', 'crm_stage_revised')
        counts = {}
        for name in names:
            record = self._ref(name)
            self.assertTrue(record, name)
            counts[record._name] = self.env[record._name].with_context(active_test=False).search_count([]) - 1
        plans = self._ref('project_template_survey').line_ids.plan_id
        for name in names:
            self._ref(name).unlink()
        plans.filtered(lambda plan: not self.env['dobtor.project.template.line'].search_count(
            [('plan_id', '=', plan.id)])).unlink()
        counts['mail.activity.plan'] = self.env['mail.activity.plan'].with_context(active_test=False).search_count([])
        self._upgrade()
        for name in names:
            self.assertFalse(self._ref(name), name)
        for model, count in counts.items():
            self.assertEqual(self.env[model].with_context(active_test=False).search_count([]), count, model)

    def _native_stages(self):
        """回到剛裝好原生模組時的狀態：四個商機階段與四個專案階段都在、沒有人用。"""
        self.env['crm.lead'].with_context(active_test=False).search([]).stage_id = self._ref('crm_stage_first')
        self.env['project.project'].with_context(active_test=False).search([]).stage_id = self._ref('case_stage_running')
        for xmlids, model in ((NATIVE_LEAD_STAGES, 'crm.stage'), (NATIVE_PROJECT_STAGES, 'project.project.stage')):
            for xmlid in xmlids:
                stage = self.env.ref(xmlid, raise_if_not_found=False)
                if stage and 'active' in stage._fields:
                    stage.active = True
                elif not stage:
                    self.env['ir.model.data']._update_xmlids(
                        [{'xml_id': xmlid, 'record': self.env[model].create({'name': xmlid}), 'noupdate': True}])

    def test_native_stages_in_use_are_kept(self):
        self._native_stages()
        used_lead, used_project = self.env.ref('crm.stage_lead2'), self.env.ref('project.project_project_stage_1')
        archived = self.env['crm.lead'].create({'name': 'L', 'stage_id': used_lead.id})
        archived.active = False
        self.env['project.project'].create({'name': 'P', 'stage_id': used_project.id})
        post_init_hook(self.env)
        self.assertEqual([x for x in NATIVE_LEAD_STAGES if self.env.ref(x, raise_if_not_found=False)],
                         ['crm.stage_lead2'], '已封存的商機也算使用中')
        self.assertEqual([x for x in NATIVE_PROJECT_STAGES if self.env.ref(x).active],
                         ['project.project_project_stage_1'])

    def test_native_stages_stay_away_after_native_upgrade(self):
        self._native_stages()
        post_init_hook(self.env)
        self._upgrade('crm', ['data/crm_stage_data.xml'])
        self._upgrade('project', ['data/project_data.xml'])
        self.assertFalse([x for x in NATIVE_LEAD_STAGES if self.env.ref(x, raise_if_not_found=False)])
        self.assertFalse([x for x in NATIVE_PROJECT_STAGES if self.env.ref(x).active])

    def test_native_lost_reasons_are_archived(self):
        Reason = self.env['crm.lost.reason']
        ours = self.env['ir.model.data'].search([('module', '=', MODULE), ('model', '=', 'crm.lost.reason')]).mapped('res_id')
        natives = Reason.union(*map(self.env.ref, NATIVE_LOST_REASONS))
        self.assertFalse(natives & Reason.search([]), '安裝後只留地政的')
        self.assertLessEqual(set(ours), set(Reason.search([]).ids))
        natives.active = True
        lead = self.env['crm.lead'].create({'name': 'L', 'lost_reason_id': natives[0].id})
        own = Reason.create({'name': 'Own'})
        natives[2].unlink()  # 客戶自己刪掉的不可讓安裝或升級失敗
        post_init_hook(self.env)
        self.assertFalse(natives[:2] & Reason.search([]))
        self.assertEqual(lead.lost_reason_id, natives[0], '用過的諮詢保留原因')
        self.assertTrue(own.active, '客戶自建的不動')
        self._upgrade('crm', ['data/crm_lost_reason_data.xml'])
        self.assertFalse(natives[:2] & Reason.search([]), '原生模組升級後不會回來')

    def test_visit_properties(self):
        mine = [{'name': 'mine', 'string': 'Mine', 'type': 'char', 'default': ''}]
        with_own, empty = self.env['crm.team'].create([{'name': 'Own'}, {'name': 'Empty'}])
        with_own.lead_properties_definition = mine
        post_init_hook(self.env)
        self.assertEqual([p['name'] for p in with_own.lead_properties_definition], ['mine'], '已有自訂欄位不覆蓋')
        self.assertEqual([(p['string'], p['type']) for p in empty.lead_properties_definition], [
            ('諮詢方式', 'selection'), ('晤談結果', 'selection'), ('會議室', 'char'), ('當事人人數', 'integer')])
        options = [[label for _key, label in p['selection']] for p in VISIT_PROPERTIES[:2]]
        self.assertEqual(options, [['到所', '電話', 'LINE', '官網'], ['免費', '收談話費', '當場簽委任', '其他']])
        user = new_test_user(self.env, 'install_handler', groups=MODULE + '.group_land_user')
        lead = self.env['crm.lead'].with_user(user).create({'name': 'L', 'type': 'opportunity', 'team_id': empty.id})
        lead.lead_properties = {'land_consult_channel': 'line', 'land_party_count': 3}
        self.env.flush_all()
        self.env.invalidate_all()
        values = {p['name']: p['value'] for p in lead.read(['lead_properties'])[0]['lead_properties']}
        self.assertEqual((values['land_consult_channel'], values['land_party_count']), ('line', 3))

    def test_optional_modules_are_not_required(self):
        depends = self.env['ir.module.module'].search([('name', '=', MODULE)]).upstream_dependencies(
            exclude_states=('uninstallable',)).mapped('name')
        self.assertIn('dobtor_mail_activity_project', depends)
        self.assertFalse({'dobtor_project', 'dobtor_line_message', 'dobtor_helpdesk'} & set(depends))

    def test_shared_modules_do_not_mention_land(self):
        """共用模組給所有客戶用，不可出現地政內容或引用本模組。"""
        for module in ('dobtor_mail_activity', 'dobtor_mail_activity_project', 'dobtor_mail_activity_crm'):
            checked = 0
            for folder, _folders, names in os.walk(get_module_path(module)):
                for name in names:
                    if not name.endswith(('.py', '.xml', '.js', '.scss', '.csv', '.po', '.pot')):
                        continue
                    checked += 1
                    with open(os.path.join(folder, name), encoding='utf-8') as source:
                        self.assertNotRegex(source.read(), r'地政|永然|dobtor_land', os.path.join(folder, name))
            self.assertGreater(checked, 10, module)
            self.assertFalse(self.env['ir.model.data'].search_count(
                [('module', '=', module), ('name', '=like', 'land%')]))

    def test_upgrade_to_the_office_codes(self):
        """2.2.0：案由改用永然代碼表。從舊的 19 種升級：沒改過的改名、補建新的，客戶改過的不動。"""
        import importlib.util
        from odoo.modules.module import get_module_path
        path = os.path.join(get_module_path(MODULE), 'migrations', '18.0.2.2.0', 'post-migrate.py')
        spec = importlib.util.spec_from_file_location('land_migrate_2_2', path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        Type = self.env['dobtor.project.type'].with_context(active_test=False)
        # 回到 2.1 的樣子：分類是共用模組升級時由文字建出的（沒有 xmlid）
        old_category = self.env['dobtor.project.type.category'].create({'name': '舊分類'})
        unused_category = self.env['dobtor.project.type.category'].create({'name': '標示與測量'})
        for xmlid, (old, _new, _group, _sequence, _active) in migration.TYPES.items():
            self._ref(xmlid).write({'name': old, 'category_id': old_category.id, 'active': True})
        self._ref('case_type_survey').name = '土地鑑界'  # 客戶改過
        for xmlid, (old, _new) in migration.TEMPLATES.items():
            self._ref(xmlid).name = old
        self._ref('project_template_other').project_type_id = self._ref('case_type_other')
        category_m = self._ref('case_category_m')
        new_types = self._ref('case_type_a02') | Type.search([('category_id', '=', category_m.id)])
        self.env['project.project'].create({'name': 'Old case', 'project_type_id': self._ref('case_type_sale').id})
        new_types.unlink()
        category_m.unlink()
        self.env.flush_all()
        migration.migrate(self.env.cr, '18.0.2.1.1')
        self.env.invalidate_all()
        sale = self._ref('case_type_sale')
        self.assertEqual((sale.name, sale.group_name, sale.with_context(lang='zh_TW').name), ('一般買賣', 'A 買賣移轉', '一般買賣'))
        self.assertEqual(self.env['project.project'].search([('name', '=', 'Old case')]).project_type_id, sale)
        self.assertEqual((self._ref('case_type_survey').name, self._ref('case_type_survey').group_name), ('土地鑑界', '舊分類'))
        self.assertEqual(self._ref('case_type_a02').name, '親屬買賣', '新的案由補建')
        self.assertEqual(self._ref('case_type_m01').group_name, 'M 契約及法律文書', '大類與案由一起補建')
        self.assertTrue(old_category.exists(), '客戶改過名稱的案由還在用舊分類')
        self.assertFalse(unused_category.exists(), '沒有案由使用的舊分類刪除')
        self.assertEqual(self.env['dobtor.project.type.category'].search_count([('code', '!=', False)]), 15)
        self.assertFalse(self._ref('case_type_exchange').active)
        self.assertFalse(self._ref('project_template_exchange').active)
        other = self._ref('project_template_other')
        self.assertEqual((other.name, other.project_type_id), ('通用（確認、辦理、回報）', self.env['dobtor.project.type']))
        self.assertEqual(self._ref('project_template_mediation').name, '和解移轉（標準）')
        self.assertEqual(Type.search_count([('id', 'in', self.env['ir.model.data'].search(
            [('module', '=', MODULE), ('model', '=', 'dobtor.project.type')]).mapped('res_id'))]), 71)

