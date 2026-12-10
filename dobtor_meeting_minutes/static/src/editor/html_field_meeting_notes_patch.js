/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { HtmlField } from "@html_editor/fields/html_field";
import { MeetingNotesPlugin } from "@dobtor_meeting_minutes/editor/meeting_notes_plugin";
import { InteractivePagePlugin } from "@dobtor_meeting_minutes/editor/interactive_page/interactive_page_plugin";
import { interactivePageEmbedding } from "@dobtor_meeting_minutes/editor/interactive_page/interactive_page_embedding";

// 只掛在筆記／會議記錄的內容欄位
patch(HtmlField.prototype, {
    get isNoteMemo() {
        return this.props.record.resModel === "note.note" && this.props.name === "memo";
    },

    getConfig() {
        const config = super.getConfig();
        if (this.isNoteMemo) {
            config.Plugins = [...config.Plugins, MeetingNotesPlugin];
            if (this.props.embeddedComponents) {
                config.Plugins = [...config.Plugins, InteractivePagePlugin];
                config.resources = config.resources || {};
                config.resources.embedded_components = [
                    ...(config.resources.embedded_components || []),
                    interactivePageEmbedding,
                ];
            }
        }
        return config;
    },

    getReadonlyConfig() {
        const config = super.getReadonlyConfig();
        if (this.isNoteMemo && this.props.embeddedComponents) {
            config.embeddedComponents = [
                ...(config.embeddedComponents || []),
                interactivePageEmbedding,
            ];
        }
        return config;
    },
});
