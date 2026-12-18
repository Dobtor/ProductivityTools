# -*- coding: utf-8 -*-
"""機密案件（可見範圍＝受邀成員）：不讓沒受邀的人從其他紀錄讀到案件的卷號與名稱。

Odoo 的多對一欄位只看「這筆紀錄看不看得到」，名稱一律以 sudo 取得，所以看得到諮詢或待辦的人，
就會看到它連結的案件名稱。只在裝了本模組時遮蔽，其他客戶的商機與待辦畫面不變。
待辦本身的可見範圍在 security/groups.xml。
"""
from itertools import groupby

from odoo import _, api, models
from odoo.exceptions import AccessError


def _hidden_case_ids(env, case_ids):
    """case_ids 之中，目前使用者看不到的。"""
    if env.su or not case_ids:
        return set()
    cases = env['project.project'].browse(case_ids).exists()
    return set(cases.ids) - set(cases._filtered_access('read').ids)


class ProjectProject(models.Model):
    _inherit = 'project.project'

    @api.model_create_multi
    def create(self, vals_list):
        # 新增時還沒有任何受邀成員，直接建成機密會被記錄規則擋下；先建立，邀請後再改
        confidential = [vals.get('privacy_visibility') == 'followers' for vals in vals_list]
        cases = super().create([
            {**vals, 'privacy_visibility': 'employees'} if flag else vals
            for vals, flag in zip(vals_list, confidential)])
        to_hide = self.browse([case.id for case, flag in zip(cases, confidential) if flag])
        if to_hide:
            to_hide.write({'privacy_visibility': 'followers'})
        return cases

    def write(self, vals):
        result = super().write(vals)
        if {'privacy_visibility', 'user_id', 'assistant_id'} & vals.keys():
            self._invite_case_team(include_current_user='privacy_visibility' in vals)
        return result

    def _invite_case_team(self, include_current_user=True):
        """機密案件的承辦、協辦，以及把案件設成機密的人，都算受邀。

        原生不會邀請改設定的人，存檔後自己就看不到，整筆存檔會失敗；協辦也會看不到自己要辦的案件。
        """
        for case in self.sudo().filtered(lambda project: project.privacy_visibility == 'followers'):
            users = case.user_id | case.assistant_id
            if include_current_user and not self.env.user._is_superuser():
                users |= self.env.user
            missing = users.partner_id - case.message_partner_ids
            if missing:
                case.message_subscribe(missing.ids)

    @api.model
    def _mask_hidden_cases(self, records, fnames, rows):
        """read()：看不到的案件當作沒有值。"""
        if 'project_id' not in fnames or self.env.su:
            return rows
        hidden = _hidden_case_ids(self.env, records.sudo().project_id.ids)
        for row in rows if hidden else ():
            value = row.get('project_id')
            if value and (value[0] if isinstance(value, tuple) else value) in hidden:
                row['project_id'] = False
        return rows

    @api.model
    def _mask_hidden_case_groups(self, groups, groupby_fields):
        """read_group()：保留分組與筆數（點開要找得到自己的諮詢或待辦），只遮名稱。"""
        specs = [groupby_fields] if isinstance(groupby_fields, str) else groupby_fields
        if 'project_id' in specs and not self.env.su:
            hidden = _hidden_case_ids(
                self.env, [group['project_id'][0] for group in groups if group.get('project_id')])
            for group in groups:
                if group.get('project_id') and group['project_id'][0] in hidden:
                    group['project_id'] = (group['project_id'][0], _('Restricted case'))
        return groups

    @api.model
    def _export_without_hidden_cases(self, records, paths, export):
        """匯出：看不到的案件留空白。原生會整份匯出失敗，而不是只少那一欄。"""
        hidden = set()
        if any(path and path[0] == 'project_id' for path in paths):
            hidden = _hidden_case_ids(self.env, records.sudo().project_id.ids)
        if not hidden:
            return export(records, paths)
        # 不能把那幾欄換成空路徑：原生最外層會取每個路徑的最後一段。改成匯出其餘欄位再補回空白
        kept = [index for index, path in enumerate(paths) if not path or path[0] != 'project_id']
        lines = []
        for is_hidden, group in groupby(records, lambda record: record.sudo().project_id.id in hidden):
            group = records.browse([record.id for record in group])
            if not is_hidden:
                lines += export(group, paths)
                continue
            for row in export(group, [paths[index] for index in kept]) if kept else [[] for _record in group]:
                line = [''] * len(paths)
                for index, value in zip(kept, row):
                    line[index] = value
                lines.append(line)
        return lines


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    def _read_format(self, fnames, load='_classic_read'):
        return self.env['project.project']._mask_hidden_cases(self, fnames, super()._read_format(fnames, load=load))

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        return self.env['project.project']._mask_hidden_case_groups(super().read_group(
            domain, fields, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy), groupby)

    def _export_rows(self, fields, *, _is_toplevel_call=True):
        origin = super()._export_rows.__func__
        return self.env['project.project']._export_without_hidden_cases(
            self, fields, lambda records, paths: origin(records, paths, _is_toplevel_call=_is_toplevel_call))


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def _read_format(self, fnames, load='_classic_read'):
        return self.env['project.project']._mask_hidden_cases(self, fnames, super()._read_format(fnames, load=load))

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        return self.env['project.project']._mask_hidden_case_groups(super().read_group(
            domain, fields, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy), groupby)

    def _export_rows(self, fields, *, _is_toplevel_call=True):
        origin = super()._export_rows.__func__
        return self.env['project.project']._export_without_hidden_cases(
            self, fields, lambda records, paths: origin(records, paths, _is_toplevel_call=_is_toplevel_call))


class IrRule(models.Model):
    _inherit = 'ir.rule'

    def _make_access_error(self, operation, records):
        """開發者模式的權限錯誤會列出紀錄名稱，任何員工在網址加上 debug 與案件編號就讀得到案名。"""
        error = super()._make_access_error(operation, records)
        if records._name not in ('project.project', 'project.task', 'project.milestone', 'project.party'):
            return error
        message = error.args[0]
        for record in records[:6].sudo():
            message = message.replace(', %s (%s: %s' % (record.display_name, record._name, record.id),
                                      ' (%s: %s' % (record._name, record.id))
        records.sudo().invalidate_recordset()
        masked = AccessError(message)
        if hasattr(error, 'context'):
            masked.context = error.context
        return masked
