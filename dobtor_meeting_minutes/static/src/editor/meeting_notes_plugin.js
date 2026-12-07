/** @odoo-module **/

/**
 * 會議記錄手記指令（只在 note.note 的內容編輯器）：
 *   /時間標記（快捷鍵 Ctrl/Cmd+Alt+T）：插入 [HH:MM]
 *   /重點：插入「📌 重點：」段落（會議中說了／決定了什麼）
 *   /想法：插入「💡 想法：」段落（記錄者當下的判斷與疑問；內部，不給客戶看）
 * 錄音列的「📌 標記時間」也會經 meetingNotesBus 在這裡插入時間標記。
 */
import { Plugin } from "@html_editor/plugin";
import { _t } from "@web/core/l10n/translation";
import { withSequence } from "@html_editor/utils/resource";
import { closestBlock } from "@html_editor/utils/blocks";
import { meetingNotesBus, clockLabel } from "@dobtor_meeting_minutes/editor/meeting_notes_bus";

export class MeetingNotesPlugin extends Plugin {
    static id = "dobtorMeetingNotes";
    static dependencies = ["dom", "selection", "history"];

    resources = {
        user_commands: [
            {
                id: "dobtorMeetingTime",
                title: _t("Time Marker"),
                description: _t("Insert the current time, e.g. [14:05] (Ctrl/Cmd+Alt+T)"),
                icon: "fa-clock-o",
                run: this.insertTime.bind(this),
            },
            {
                id: "dobtorMeetingPoint",
                title: _t("Key Point"),
                description: _t("What was said or decided in the meeting"),
                icon: "fa-thumb-tack",
                run: () => this.insertBlock("o_mm_point", "📌", _t("Key point")),
            },
            {
                id: "dobtorMeetingThought",
                title: _t("My Thought"),
                description: _t("Your own judgement or question — kept internal, not shown to clients"),
                icon: "fa-lightbulb-o",
                run: () => this.insertBlock("o_mm_thought", "💡", _t("Thought")),
            },
        ],
        powerbox_categories: withSequence(6, { id: "dobtor_meeting_notes", name: _t("Meeting Notes") }),
        powerbox_items: [
            { categoryId: "dobtor_meeting_notes", commandId: "dobtorMeetingTime" },
            { categoryId: "dobtor_meeting_notes", commandId: "dobtorMeetingPoint" },
            { categoryId: "dobtor_meeting_notes", commandId: "dobtorMeetingThought" },
        ],
        shortcuts: [{ hotkey: "control+alt+t", commandId: "dobtorMeetingTime" }],
    };

    setup() {
        super.setup();
        this._onInsertTime = (ev) => {
            const { resId } = (this.config.getRecordInfo && this.config.getRecordInfo()) || {};
            if (ev.detail && ev.detail.noteId === resId) {
                this.insertTime();
            }
        };
        meetingNotesBus.addEventListener("INSERT_TIME", this._onInsertTime);
    }

    destroy() {
        meetingNotesBus.removeEventListener("INSERT_TIME", this._onInsertTime);
        super.destroy();
    }

    insertTime() {
        this.dependencies.dom.insert(this.document.createTextNode(`${clockLabel()} `));
        this.dependencies.history.addStep();
    }

    insertBlock(cls, icon, label) {
        // dom.insert 會把段落併進目前這一段（class 會被丟掉）→ 自己放：
        // 目前這段是空的就直接改用它，否則在它後面另起一段
        const selection = this.dependencies.selection.getEditableSelection();
        const current = closestBlock(selection.anchorNode);
        const text = `${clockLabel()} ${icon} ${label}：`;
        let p;
        if (current && current !== this.editable && current.tagName === "P" && !current.textContent.trim()) {
            p = current;
            p.replaceChildren(this.document.createTextNode(text));
        } else {
            p = this.document.createElement("p");
            p.textContent = text;
            if (current && current !== this.editable) {
                current.after(p);
            } else {
                this.editable.append(p);
            }
        }
        p.className = cls;
        this.dependencies.selection.setCursorEnd(p);
        this.dependencies.history.addStep();
    }
}
