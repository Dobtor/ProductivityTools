/** @odoo-module **/

/** 「/」選單的「互動頁」：選 HTML 檔上傳，在游標處插入。 */
import { Plugin } from "@html_editor/plugin";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { renderToElement } from "@web/core/utils/render";
import { MAX_BYTES, pickHtmlFile } from "./interactive_page_file";

export class InteractivePagePlugin extends Plugin {
    static id = "dobtorInteractivePage";
    static dependencies = ["embeddedComponents", "dom", "selection", "history"];

    resources = {
        user_commands: [
            {
                id: "dobtorInsertInteractivePage",
                title: _t("Interactive Page"),
                description: _t("Insert an HTML file that runs inside the note"),
                icon: "fa-hand-pointer-o",
                run: this.insertInteractivePage.bind(this),
            },
        ],
        powerbox_items: [
            {
                categoryId: "media",
                commandId: "dobtorInsertInteractivePage",
                isAvailable: () => this.isAuthor,
            },
        ],
    };

    setup() {
        this.isAuthor = false;
        user.hasGroup("dobtor_meeting_minutes.group_interactive_page_author").then((result) => {
            this.isAuthor = result;
        });
    }

    async insertInteractivePage() {
        const selection = this.dependencies.selection.getEditableSelection();
        const noteId = Number(this.config.getRecordInfo?.().resId) || false;
        if (!noteId) {
            this.services.notification.add(_t("Please save the note first."), { type: "warning" });
            return;
        }
        const file = await pickHtmlFile();
        if (file.size > MAX_BYTES) {
            this.services.notification.add(_t("The HTML file exceeds 5 MB."), { type: "danger" });
            return;
        }
        const pageId = await this.services.orm.call("note.interactive.page", "save_page", [
            noteId,
            file.name,
            file.html,
        ]);
        if (this.isDestroyed) {
            return;
        }
        try {
            this.dependencies.selection.setSelection(selection);
        } catch {
            // 原游標位置已不在，用目前的
        }
        this.dependencies.dom.insert(
            renderToElement("dobtor_meeting_minutes.InteractivePageBlueprint", {
                embeddedProps: JSON.stringify({ pageId }),
            })
        );
        this.dependencies.history.addStep();
    }
}
