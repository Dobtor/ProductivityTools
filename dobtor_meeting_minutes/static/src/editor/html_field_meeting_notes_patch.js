/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { HtmlField } from "@html_editor/fields/html_field";
import { MeetingNotesPlugin } from "@dobtor_meeting_minutes/editor/meeting_notes_plugin";

// 只掛在筆記／會議記錄的內容欄位
patch(HtmlField.prototype, {
    getConfig() {
        const config = super.getConfig();
        if (this.props.record.resModel === "note.note" && this.props.name === "memo") {
            config.Plugins = [...config.Plugins, MeetingNotesPlugin];
        }
        return config;
    },
});
