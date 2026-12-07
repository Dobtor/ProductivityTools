/** @odoo-module **/
/**
 * 參考資料（會議記錄、相關筆記）：一行一個「類型＋可點的標題」，同列後方 × 解除關聯；下方「加入既有會議記錄」開選擇視窗加入。
 * 點標題以彈窗打開那份會議記錄或筆記，不切換畫面（先存未儲存的變更；關閉後重新讀取標題）。加入、解除後立即存檔。
 */
import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSelectCreate } from "@web/views/fields/relational_utils";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

export class NoteLinksField extends Component {
    static template = "dobtor_meeting_minutes.NoteLinksField";
    static props = { ...standardFieldProps };

    setup() {
        this.action = useService("action");
        this.selectCreate = useSelectCreate({
            resModel: "note.note",
            activeActions: { create: false, link: true },
            onSelected: (resIds) => this.addNotes(resIds),
            onCreateEdit: () => {},
        });
    }

    get list() {
        return this.props.record.data[this.props.name];
    }
    get notes() {
        return this.list.records;
    }

    typeLabel(record) {
        // 類型：會議記錄或相關筆記（筆記）
        return record.data.note_type === "meeting" ? _t("Meeting Minutes") : _t("Related Note");
    }

    async autosave() {
        if (this.props.record.resId) {
            await this.props.record.save();
        }
    }

    openSelect() {
        this.selectCreate({
            domain: [["id", "not in", this.notes.map((r) => r.resId)]],
            context: {},
            title: _t("Add Existing Reference Materials"),
        });
    }

    async addNotes(resIds) {
        if (!resIds || !resIds.length) {
            return;
        }
        await this.list.addAndRemove({ add: resIds });
        await this.autosave();
    }

    async unlink(record) {
        await this.list.forget(record);
        await this.autosave();
    }

    async openNote(record) {
        // 已存在的記錄先存未儲存的變更；新建待辦的精靈不存（存了會先建出精靈記錄）
        if (this.props.record.resId && this.props.record.isDirty && !(await this.props.record.save())) {
            return;
        }
        await this.action.doAction(
            {
                type: "ir.actions.act_window",
                name: record.data.display_name,
                res_model: "note.note",
                res_id: record.resId,
                views: [[false, "form"]],
                target: "new",
            },
            {
                // 彈窗裡改了標題 → 關閉後重新讀取，清單顯示最新名稱
                onClose: () => this.props.record.resId && this.props.record.load(),
            }
        );
    }
}

registry.category("fields").add("note_links", {
    component: NoteLinksField,
    supportedTypes: ["many2many"],
    relatedFields: [
        { name: "display_name", type: "char" },
        // 只拿來判斷類型標籤；宣告成 selection 會因為沒有選項清單，在「加入」時 parseServerValue 報錯
        { name: "note_type", type: "char" },
    ],
});
