# -*- coding: utf-8 -*-
"""裝了地政模組之後，整個系統的介面用語：專案→案件、任務→步驟、商機→諮詢。

只有一份對照表，套用在「輸出」的地方，不改寫任何記錄，所以原生模組升級、卸載本模組都不受影響：

- 視圖：ir.ui.view.postprocess_and_fields（在視圖快取之內，只在第一次載入時計算）
- 欄位名稱、說明、選項：fields_get（變更紀錄、匯出、篩選、分組都用這一份）
- 選單、動作、聊天區的訊息類型與單據名稱：各自的輸出方法
- 程式裡的 _()：在套入變數之前替換，所以變數裡的案名、人名不會被改
- 網頁前端：session_info 帶著同一份對照，由 static/src/land_terms.js 套用在前端譯文

使用者輸入的資料（記錄名稱、內文、階段名稱）都不經過這些地方。
"""
import functools
import re
import threading

from odoo import api, models, tools
from odoo.addons.mail.controllers.thread import ThreadController
from odoo.http import request, route
from odoo.modules.registry import Registry
from odoo.service import model as service_model
from odoo.tools import translate

# 長詞優先；一次掃描完成，換好的字不會再被換。
ZH = {
    # 專案
    '專案經理': '承辦地政士', '專案管理者': '承辦地政士', '專案管理人': '承辦地政士', '專案負責人': '承辦地政士',
    '專案主管': '承辦地政士', '項目經理': '承辦地政士', '專案類型': '案由', '專案編號': '卷號',
    '專案項目': '案件', '專案': '案件',
    '項目管理流程': '案件管理流程', '項目里程碑': '案件里程碑', '項目成本': '案件成本', '該項目目前': '該案件目前',
    '項目的可見性': '案件的可見性', '該項目與任何公司': '該案件與任何公司', '項目的公司': '案件的公司',
    '與項目相關': '與案件相關',
    # 任務
    '子任務': '子步驟', '母項任務': '上層步驟', '父任務': '上層步驟', '母任務': '上層步驟', '任務管道': '步驟',
    '任務': '步驟',
    # 商機。原生譯文的 Lead 有「潛在商機」「潛在客戶」「線索」三種
    '商機/線索': '諮詢', '潛在商機/商機': '諮詢', '潛在商機和商機': '諮詢', '潛在商機或商機': '諮詢', '潛在商機與商機': '諮詢',
    '潛在客戶/銷售機會': '諮詢', '潛在客戶 / 銷售機會': '諮詢', '潛在客戶/機會': '諮詢', '潛在客戶/商機': '諮詢',
    '線索/商機': '諮詢', '線索/銷售機會': '諮詢', '潛在商機': '諮詢', '潛在客戶': '諮詢', '線索': '諮詢',
    '商機漏斗': '諮詢', '銷售漏斗': '諮詢', '業務漏斗': '諮詢', '銷售機會': '諮詢', '業務商機': '諮詢', '商機': '諮詢',
    '你的管道': '你的諮詢', '您的管道': '您的諮詢', '團隊的管道': '團隊的諮詢', '個人管道': '個人諮詢', '我的管道': '我的諮詢',
}
EN = {
    'project manager': 'Land Agent in Charge', 'project managers': 'Land Agents in Charge',
    'project type': 'Case Type', 'project types': 'Case Types', 'project number': 'Case No.',
    'project': 'Case', 'projects': 'Cases',
    'sub-task': 'Sub-step', 'sub-tasks': 'Sub-steps', 'subtask': 'Sub-step', 'subtasks': 'Sub-steps',
    'task': 'Step', 'tasks': 'Steps',
    'lead/opportunity': 'Consultation', 'leads/opportunities': 'Consultations', 'leads & opportunities': 'Consultations',
    'leads and opportunities': 'Consultations', 'lead or opportunity': 'Consultation',
    'an opportunity': 'A Consultation', 'opportunity': 'Consultation', 'opportunities': 'Consultations',
    'lead': 'Consultation', 'leads': 'Consultations', 'pipeline': 'Consultations',
}
# 比對到但原樣保留：動詞的 lead、交期
KEEP = (
    'lead time', 'lead times', 'lead the', 'this leads to', 'that leads to', 'can lead to', 'may lead to', 'will lead to')

# 不動的部分：HTML 標記與實體、佔位符、網址、像 project.task 或 fa-tasks 的程式識別字
PROTECTED = (
    r'<[^<>]*>|&\w+;|%\([^()]*\)[a-zA-Z]|%[a-zA-Z]|\$?\{[^{}]*\}|https?://[^\s"<>]+'
    r'|[\w-]+(?:[._/@][\w-]+)*[._@][\w-]+|fa-[\w-]+'
)


def _build_pattern():
    """Python 與 JavaScript 共用的寫法（不用具名群組）。"""
    words = sorted([*EN, *KEEP], key=len, reverse=True)
    return '(%s)|(%s)|(%s)' % (
        PROTECTED,
        '|'.join(re.escape(word).replace('/', r'\/') for word in sorted(ZH, key=len, reverse=True)),
        r'\b(?:%s)\b' % '|'.join(re.sub(r'([&/-])', r'\\\1', word) for word in words),
    )


PATTERN = _build_pattern()
# 標記裡會顯示出來的屬性仍要換，例如 <i class="fa fa-tasks" title="任務"/>
TAG_ATTRIBUTES = r'''((?:^|\s)(?:title|aria-label|placeholder|alt|string|data-tooltip)\s*=\s*)("[^"]*"|'[^']*')'''
_pattern = re.compile(PATTERN, re.IGNORECASE | re.ASCII)
_tag_attributes = re.compile(TAG_ATTRIBUTES)
# 先用簡單的比對排除絕大多數不含這些字的文字
_quick = re.compile('專案|任務|商機|潛在客戶|線索|漏斗|機會|管道|項目|project|task|opportunit|lead|pipeline', re.IGNORECASE)

# 只在某個模型的畫面上、而且整段文字相同才換：這些字在別處是一般用語，不能全面替換
MODEL_TERMS = {
    'crm.lead': {
        '成交': '已委任', '已損失': '沒有委任', '損失原因': '未委任原因', '銷售人員': '接案人員', '銷售團隊': '接案團隊',
        '啟用': '處理中與已委任', '未啟用': '已收起',
        'Won': 'Engaged', 'Lost': 'Not Engaged', 'Lost Reason': 'Reason for Not Engaging',
        'Salesperson': 'Received By', 'Sales Team': 'Team',
    },
    'crm.stage': {
        '為贏得階段?': '代表已委任', '銷售團隊': '接案團隊',
        'Is Won Stage?': 'Means Engaged', 'Sales Team': 'Team',
    },
    'res.config.settings': {'客戶關係管理': '諮詢', 'CRM': 'Consultations'},
}
# 動作選單：換名稱；None＝收起（付費的公司資料擴充，地政用不到）
BINDING_TERMS = {
    'crm.lead': {
        '標記為已損失': '沒有委任', 'Mark Lost': 'Not Engaged', '豐富': None, 'Enrich': None},
}

# 視圖上會顯示的屬性
ARCH_ATTRIBUTES = (
    'string', 'help', 'placeholder', 'title', 'confirm', 'confirm-title', 'confirm-label', 'cancel-label',
    'sum', 'avg', 'alt', 'aria-label', 'data-tooltip', 'data-string', 'add-label')
# 技術模型不換：那是管理系統用的，用語要和原廠文件一致。系統設定頁要換，否則「專案」和選單上的「案件」對不起來
EXCLUDED_MODELS = re.compile(
    r'^(ir\.|base\.|bus\.|website|web_editor\.|'
    r'res\.(config$|config\.installer|groups|lang|country|currency|users\.(apikeys|identitycheck|log|settings))|mail\.(template|alias))')


def _match_case(source, target):
    if source.isupper() and len(source) > 1:
        return target.upper()
    return target if source[:1].isupper() else target.lower()


def _replace_match(match):
    protected, chinese, english = match.groups()
    if chinese:
        return ZH[chinese]
    if english:
        target = EN.get(english.lower())
        return _match_case(english, target) if target else english
    if protected.startswith('<'):
        return _tag_attributes.sub(lambda m: m.group(1) + _pattern.sub(_replace_match, m.group(2)), protected)
    return protected


@functools.lru_cache(maxsize=16384)
def _replace(text):
    return _pattern.sub(_replace_match, text)


def replace(text, lang='zh_TW'):
    """把介面文字換成地政用語；其他語言原樣傳回。text 必須是介面文字，不可以是使用者的資料。"""
    if not text or not isinstance(text, str) or not (lang or 'en_US').startswith(('zh_TW', 'zh_HK', 'en')):
        return text
    if not _quick.search(text):
        return text
    result = _replace(str(text))
    return result if type(text) is str else type(text)(result)  # 保留 Markup


# ---------------------------------------------------------------------- 適用範圍
def _is_frontend():
    """網站與入口網站不套用，那是給客戶看的原生畫面。"""
    return bool(request and getattr(request, 'is_frontend', False))


def _is_installed():
    """目前處理的資料庫有沒有裝本模組：同一個服務可能有好幾個資料庫。"""
    dbname = getattr(threading.current_thread(), 'dbname', None)
    registry = dbname and Registry.registries.d.get(dbname)
    return bool(registry) and LandTerms._name in registry.models


def _wrap_translations():
    """程式裡的 _()、env._()、延遲翻譯最後都走 get_translation，在套入變數之前替換。"""
    native = translate.get_translation
    if getattr(native, 'land_terms', False):
        return

    @functools.wraps(native)
    def get_translation(module, lang, source, args):
        if not _is_installed() or _is_frontend():
            return native(module, lang, source, args)
        template = native(module, lang, source, ())
        replaced = replace(template, lang)
        if replaced == template:
            return native(module, lang, source, args)
        if not args:
            return replaced
        # 變數裡的延遲翻譯要用原本的語言；格式化仍交給原生（處理 Markup 與錯誤）
        values = {
            key: value._translate(lang) if isinstance(value, translate.LazyGettext) else value
            for key, value in (args.items() if isinstance(args, dict) else enumerate(args))}
        return native('base', 'en_US', replaced, values if isinstance(args, dict) else tuple(values.values()))

    get_translation.land_terms = True
    translate.get_translation = api.get_translation = get_translation

    native_constraint = service_model.translate_sql_constraint

    @functools.wraps(native_constraint)
    def translate_sql_constraint(cr, key, lang):
        message = native_constraint(cr, key, lang)
        return replace(message, lang) if _is_installed() and not _is_frontend() else message

    service_model.translate_sql_constraint = translate_sql_constraint


class LandTerms(models.AbstractModel):
    """套用點的共同判斷；也用來辨認資料庫有沒有裝本模組。"""
    _name = 'land.terms'
    _description = 'Land Office Wording'

    @api.model
    def _replace(self, text):
        replaced = replace(text, self.env.lang or 'en_US')
        # 大多數文字不用換，真的不同時才查使用者：入口網站使用者（例如共享的案件）看到的是原生用語
        return text if replaced == text or _is_frontend() or not self.env.user._is_internal() else replaced

    @api.model
    def _replace_for(self, model, text):
        """模型專用的整段替換優先，其餘用共同的對照。"""
        special = MODEL_TERMS.get(model, {}).get(text.strip()) if isinstance(text, str) else None
        if special and (self.env.lang or 'en_US').startswith(('zh_TW', 'zh_HK', 'en')) \
                and not _is_frontend() and self.env.user._is_internal():
            return special
        return self._replace(text)

    @api.model
    def _replace_keys(self, values, *keys):
        for key in keys:
            if values.get(key):
                values[key] = self._replace(values[key])
        return values

    @api.model
    def _client_terms(self):
        """給網頁前端的同一份對照。"""
        return {
            'pattern': PATTERN, 'attributes': TAG_ATTRIBUTES, 'zh': ZH, 'en': EN,
        } if (self.env.lang or 'en_US').startswith(('zh_TW', 'zh_HK', 'en')) else False


_wrap_translations()


# ---------------------------------------------------------------------- 視圖與欄位
class IrUiView(models.Model):
    _inherit = 'ir.ui.view'

    def postprocess_and_fields(self, node, model=None, **options):
        model_name = model or self.model or ''
        if not EXCLUDED_MODELS.match(model_name):
            terms = self.env['land.terms']
            for element in node.iter():
                if not isinstance(element.tag, str):
                    continue
                for name in ARCH_ATTRIBUTES:
                    if value := element.get(name):
                        replaced = terms._replace_for(model_name, value)
                        if replaced != value:
                            element.set(name, replaced)
                if element.text:
                    element.text = terms._replace_for(model_name, element.text)
                if element.tail:
                    element.tail = terms._replace_for(model_name, element.tail)
        return super().postprocess_and_fields(node, model=model, **options)


class Base(models.AbstractModel):
    _inherit = 'base'

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type='form', **options):
        """視圖快取原本不分使用者；用語只給內部使用者，所以分開存。"""
        return super()._get_view_cache_key(view_id, view_type, **options) + (self.env.user._is_internal(),)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        result = super().fields_get(allfields, attributes)
        if EXCLUDED_MODELS.match(self._name):
            return result
        terms = self.env['land.terms']
        for description in result.values():
            terms._replace_keys(description, 'help')
            if description.get('string'):
                description['string'] = terms._replace_for(self._name, description['string'])
            if description.get('selection'):
                description['selection'] = [
                    (value, terms._replace(label)) for value, label in description['selection']]
        return result


class AccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        """分析帳戶欄位的名稱取自分析計劃（原廠那筆叫「專案」），在 base 之後才寫入，所以這裡再換一次。"""
        result = super().fields_get(allfields, attributes)
        if 'account_id' in result:
            self.env['land.terms']._replace_keys(result['account_id'], 'string')
        return result


class ProjectProject(models.Model):
    _inherit = 'project.project'

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        result = super().fields_get(allfields, attributes)
        if 'account_id' in result:
            self.env['land.terms']._replace_keys(result['account_id'], 'string')
        return result


# ---------------------------------------------------------------------- 選單、動作
class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    @tools.ormcache_context('self._uid', 'debug', keys=('lang',))
    def load_menus(self, debug):
        terms = self.env['land.terms']
        return {
            key: terms._replace_keys(dict(menu), 'name') for key, menu in super().load_menus(debug).items()}


class IrActions(models.Model):
    _inherit = 'ir.actions.actions'

    def _get_action_dict(self):
        return self.env['land.terms']._replace_keys(super()._get_action_dict(), 'name', 'display_name', 'help')

    @api.model
    def get_bindings(self, model_name):
        terms = self.env['land.terms']
        special = BINDING_TERMS.get(model_name, {}) if self.env.user._is_internal() else {}
        result = {}
        for binding, actions in super().get_bindings(model_name).items():
            result[binding] = []
            for action in actions:
                name = special.get(action.get('name'), action.get('name'))
                if name:
                    result[binding].append(terms._replace_keys(dict(action, name=name), 'name'))
        return result


class IrEmbeddedActions(models.Model):
    _inherit = 'ir.embedded.actions'

    def read(self, fields=None, load='_classic_read'):
        """內嵌動作的頁籤。使用者自己存的（有 user_id 或不是由模組建立）不換。"""
        rows = super().read(fields, load)
        shipped = set(self.sudo().filtered(lambda action: not action.is_deletable).ids)
        for row in rows:
            if row.get('id') in shipped:
                self.env['land.terms']._replace_keys(row, 'name')
        return rows


class IrModel(models.Model):
    _inherit = 'ir.model'

    @api.depends_context('lang')
    def _compute_display_name(self):
        """選單據類型的欄位（待辦轉移設定、活動計劃）與聊天區的單據名稱；技術欄位 name 不變。"""
        super()._compute_display_name()
        terms = self.env['land.terms']
        for model in self:
            model.display_name = terms._replace(model.display_name)

    @api.model
    def _display_name_for(self, models):
        terms = self.env['land.terms']
        return [terms._replace_keys(row, 'display_name') for row in super()._display_name_for(models)]


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    def session_info(self):
        result = super().session_info()
        if self.env.user._is_internal():
            result['land_terms'] = self.env['land.terms']._client_terms()
        return result


# ---------------------------------------------------------------------- 聊天區、提醒
class MailThread(models.AbstractModel):
    _inherit = 'mail.thread'

    def _creation_message(self):
        message = super()._creation_message()
        # 原生預設的訊息只有「單據名稱＋建立」，單據名稱來自 ir.model；自己寫訊息的模型不走這裡
        doc_name = self.env['ir.model']._get(self._name).name
        native = translate.get_translation('mail', self.env.lang or 'en_US', '%s created', (doc_name,))
        return self.env['land.terms']._replace(message) if message == native else message

    def _notify_by_email_prepare_rendering_context(self, message, msg_vals=False, model_description=False, **kwargs):
        """通知信的「檢視 ○○」按鈕。"""
        return super()._notify_by_email_prepare_rendering_context(
            message, msg_vals=msg_vals, model_description=self.env['land.terms']._replace(model_description), **kwargs)


class MailMessage(models.Model):
    _inherit = 'mail.message'

    def _to_store(self, store, /, **kwargs):
        super()._to_store(store, **kwargs)
        for values in (store.data.get('mail.message') or {}).values():
            self.env['land.terms']._replace_keys(values, 'subtype_description')


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model
    def _get_activity_groups(self):
        terms = self.env['land.terms']
        return [terms._replace_keys(group, 'name') for group in super()._get_activity_groups()]


class LandThreadController(ThreadController):

    @route()
    def read_subscription_data(self, follower_id):
        """追蹤者可以選的通知類型。"""
        terms = request.env['land.terms']
        return [terms._replace_keys(row, 'name') for row in super().read_subscription_data(follower_id)]
