# -*- coding: utf-8 -*-
"""機密案件（可見範圍＝受邀成員）：不讓沒受邀的人從其他紀錄讀到案件的卷號與名稱。

Odoo 的多對一欄位只看「這筆紀錄看不看得到」，名稱一律以 sudo 取得，所以看得到諮詢或待辦的人，
就會看到它連結的案件名稱。只在裝了本模組時遮蔽，其他客戶的畫面不變。
待辦本身的可見範圍在 security/groups.xml。
"""
import itertools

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


class Base(models.AbstractModel):
    """所有連到案件的欄位一律遮蔽，不必逐一列出模型：諮詢、待辦、報價單、工時，
    以及沒有依賴的模組（例如會議記錄）。只有名稱中途經過 read()／read_group()／匯出時才處理，
    程式內直接取欄位不受影響。"""
    _inherit = 'base'

    @api.model
    def _case_fields(self, names):
        """names 之中，連到專案的多對一欄位。"""
        if self.env.su:
            return []
        return [name for name in names if name in self._fields and self._fields[name].type == 'many2one'
                and self._fields[name].comodel_name == 'project.project']

    def _read_format(self, fnames, load='_classic_read'):
        """看不到的案件當作沒有值。web_read、清單、onchange 也都經過這裡。"""
        rows = super()._read_format(fnames, load=load)
        for name in self._case_fields(fnames):
            def case_id(row, name=name):
                value = row.get(name)
                return value[0] if isinstance(value, tuple) else value
            hidden = _hidden_case_ids(self.env, list({case_id(row) for row in rows if case_id(row)}))
            for row in rows if hidden else ():
                if case_id(row) in hidden:
                    row[name] = False
        return rows

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        """保留分組與筆數（點開要找得到自己的諮詢或待辦），只遮名稱。"""
        groups = super().read_group(
            domain, fields, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy)
        for name in self._case_fields([groupby] if isinstance(groupby, str) else groupby):
            hidden = _hidden_case_ids(self.env, [group[name][0] for group in groups if group.get(name)])
            for group in groups:
                if group.get(name) and group[name][0] in hidden:
                    group[name] = (group[name][0], _('Restricted case'))
        return groups

    def _export_rows(self, fields, *, _is_toplevel_call=True):
        """看不到的案件留空白。原生會整份匯出失敗，而不是只少那一欄。"""
        names = self._case_fields({path[0] for path in fields if path})
        hidden = {
            name: _hidden_case_ids(self.env, self.sudo()[name].ids) for name in names}
        if not any(hidden.values()):
            return super()._export_rows(fields, _is_toplevel_call=_is_toplevel_call)

        def blank(record):
            return tuple(name for name in names if record.sudo()[name].id in hidden[name])
        lines = []
        for blank_names, group in itertools.groupby(self, blank):
            group = self.browse([record.id for record in group])
            # 不能換成空路徑：原生最外層會取每個路徑的最後一段。改成匯出其餘欄位再補回空白
            kept = [index for index, path in enumerate(fields) if not path or path[0] not in blank_names]
            rows = super(Base, group)._export_rows(
                [fields[index] for index in kept], _is_toplevel_call=_is_toplevel_call) if kept else [[] for _r in group]
            for row in rows:
                line = [''] * len(fields)
                for index, value in zip(kept, row):
                    line[index] = value
                lines.append(line)
        return lines


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def _project_fill_empty(self):
        """步驟、案件上的待辦一律填上案件，每週待辦依案件分組才完整。"""
        return True

    def _keep_out_of_hidden_cases(self, previous):
        """把待辦指到自己看不到的案件：不計入，維持原本的案件。previous：{待辦 id: 原本的案件 id}。

        不擋下動作：會議記錄等流程會替使用者帶入案件，他不一定看得到。以 sudo 帶入的照常。
        """
        if self.env.su:
            return
        changed = self.sudo().filtered(lambda a: a.project_id.id != previous.get(a.id, False)
                                       and a.res_model not in ('project.task', 'project.project'))
        hidden = _hidden_case_ids(self.env, changed.project_id.ids)
        changed.filtered(lambda a: a.project_id.id in hidden)._project_set(
            {a.id: previous.get(a.id, False) for a in changed})

    @api.model_create_multi
    def create(self, vals_list):
        activities = super().create(vals_list)
        activities._keep_out_of_hidden_cases({})
        return activities

    def write(self, vals):
        if self.env.su or not {'project_id', 'res_model_id', 'res_model', 'res_id', 'target_ref'} & vals.keys():
            return super().write(vals)
        previous = {activity.id: activity.project_id.id for activity in self.sudo()}
        result = super().write(vals)
        self._keep_out_of_hidden_cases(previous)
        return result


class MailTrackingValue(models.Model):
    _inherit = 'mail.tracking.value'

    def _hidden_case_trackings(self):
        """{追蹤值 id: 要遮的欄位 {'old', 'new'}}。追蹤值存的是當時的名稱，輸出時才判斷，舊紀錄也有效。

        case_tracking_for_others：內容由改的人產生、寄給其他人，收件人不一定受邀，所以機密案件一律遮。
        """
        trackings = self.sudo().filtered(
            lambda t: t.field_id.ttype == 'many2one' and t.field_id.relation == 'project.project')
        ids = {value for t in trackings for value in (t.old_value_integer, t.new_value_integer) if value}
        if not ids:
            return {}
        cases = self.env['project.project'].sudo().browse(ids).exists()
        if self.env.context.get('case_tracking_for_others'):
            hidden = set(cases.filtered(lambda case: case.privacy_visibility == 'followers').ids)
        elif self.env.user._is_superuser():
            hidden = set()
        else:  # 追蹤值一定以 sudo 讀，所以要換回使用者本人的權限
            hidden = _hidden_case_ids(self.env(su=False), cases.ids)
        # 已刪除的案件無從判斷是不是機密，一併遮
        hidden |= ids - set(cases.ids)
        return {t.id: {side for side in ('old', 'new') if t['%s_value_integer' % side] in hidden} for t in trackings}

    def _tracking_value_format(self):
        formatted = super()._tracking_value_format()
        hidden = self._hidden_case_trackings()
        for values in formatted:
            for side in hidden.get(values['id'], ()):
                values['%sValue' % side]['value'] = _('Restricted case')
        return formatted


class MailThread(models.AbstractModel):
    _inherit = 'mail.thread'

    def _notify_by_email_prepare_rendering_context(self, message, *args, **kwargs):
        return super(MailThread, self.with_context(
            case_tracking_for_others=True))._notify_by_email_prepare_rendering_context(message, *args, **kwargs)

    def _generate_tracking_message(self, message, return_line='\n'):
        """推播通知：原生直接取追蹤值的文字，不經過格式化。"""
        text = super()._generate_tracking_message(message, return_line)
        trackings = message.sudo().with_context(case_tracking_for_others=True).tracking_value_ids
        for tracking_id, sides in trackings._hidden_case_trackings().items():
            tracking = trackings.browse(tracking_id)
            for side in sides:
                if tracking['%s_value_char' % side]:
                    text = text.replace(tracking['%s_value_char' % side], _('Restricted case'))
        return text


class IrRule(models.Model):
    _inherit = 'ir.rule'

    def _make_access_error(self, operation, records):
        """開發者模式的權限錯誤會列出紀錄名稱，任何員工在網址加上 debug 與案件編號就讀得到案名。"""
        error = super()._make_access_error(operation, records)
        if records._name not in (
                'project.project', 'project.task', 'project.milestone', 'project.party', 'mail.activity'):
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
