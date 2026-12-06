/** @odoo-module **/
/**
 * 參考資料（會議記錄）標籤：沿用 many2many 標籤（輸入框搜尋加入既有的會議記錄、標籤上的 × 移除），
 * 另外讓標題可以點：點了整頁打開那份會議記錄（麵包屑可回到待辦）。
 */
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import {
    Many2ManyTagsField,
    many2ManyTagsField,
} from "@web/views/fields/many2many_tags/many2many_tags_field";

export class NoteTagsOpenField extends Many2ManyTagsField {
    setup() {
        super.setup();
        this.action = useService("action");
    }

    getTagProps(record) {
        const props = super.getTagProps(record);
        props.onClick = (ev) => this.openNote(ev, record);
        return props;
    }

    async openNote(ev, record) {
        ev.stopPropagation();
        // 剛加入、還沒存的變更先存，回來時才不會遺失
        if (this.props.record.isDirty && !(await this.props.record.save())) {
            return;
        }
        await this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "note.note",
            res_id: record.resId,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("fields").add("note_tags_open", {
    ...many2ManyTagsField,
    component: NoteTagsOpenField,
});
