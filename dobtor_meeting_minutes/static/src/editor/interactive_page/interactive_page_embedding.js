/** @odoo-module **/

/**
 * 筆記內的互動頁（data-embedded="interactivePage"）。
 *
 * 內文只存 { pageId }，HTML 由 note.interactive.page.load_page 取得後放進 iframe。
 * 安全界線在 sandbox：只開 allow-scripts（與連結另開分頁），不可加 allow-same-origin——
 * 加了之後頁面程式就能用看筆記者的身分操作 Odoo。
 */
import { Component, onWillDestroy, onWillStart, useExternalListener, useRef, useState } from "@odoo/owl";
import { getEmbeddedProps } from "@html_editor/others/embedded_component_utils";
import { cookie } from "@web/core/browser/cookie";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { buildFrameDocument } from "./interactive_page_document";
import { MAX_BYTES, pickHtmlFile } from "./interactive_page_file";

const MIN_HEIGHT = 120;
const MAX_HEIGHT = 8000;
// load 之後這段時間內沒有回應，表示框內已不是我們放的頁面（被導到別的網址）
const PONG_TIMEOUT = 4000;

export class EmbeddedInteractivePage extends Component {
    static template = "dobtor_meeting_minutes.EmbeddedInteractivePage";
    static props = {
        host: { type: Object },
        pageId: { type: [Number, Boolean], optional: true },
        "*": true,
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.frame = useRef("frame");
        this.theme = cookie.get("color_scheme") === "dark" ? "dark" : "light";
        this.state = useState({ page: false, srcdoc: "", height: 480, blocked: false, version: 0 });
        onWillStart(() => this.load());
        useExternalListener(window, "message", this.onMessage.bind(this));
        onWillDestroy(() => clearTimeout(this.pongTimer));
    }

    async load() {
        let page = false;
        if (this.props.pageId) {
            try {
                page = await this.orm.silent.call("note.interactive.page", "load_page", [
                    this.props.pageId,
                ]);
            } catch {
                page = false;
            }
        }
        clearTimeout(this.pongTimer);
        Object.assign(this.state, {
            page: page && { id: page.id, name: page.name, noteId: page.note_id, canEdit: page.can_edit },
            srcdoc: page ? buildFrameDocument(page.html, this.theme) : "",
            blocked: false,
            version: this.state.version + 1,
        });
    }

    get emptyLabel() {
        return _t("Interactive page not found or access denied.");
    }

    get blockedLabel() {
        return _t("This page tried to open another website and was stopped.");
    }

    onMessage(ev) {
        const data = ev.data;
        if (!data || !this.frame.el || ev.source !== this.frame.el.contentWindow) {
            return;
        }
        if (data.interactivePage === "pong") {
            clearTimeout(this.pongTimer);
        } else if (data.interactivePage === "height" && Number.isFinite(data.height)) {
            this.state.height = Math.min(Math.max(data.height, MIN_HEIGHT), MAX_HEIGHT);
        }
    }

    onFrameLoad() {
        clearTimeout(this.pongTimer);
        this.pongTimer = setTimeout(() => {
            this.state.blocked = true;
        }, PONG_TIMEOUT);
        this.frame.el.contentWindow.postMessage({ interactivePage: "ping" }, "*");
    }

    onFullscreen() {
        this.frame.el?.requestFullscreen?.();
    }

    async onReplace() {
        const file = await pickHtmlFile();
        if (file.size > MAX_BYTES) {
            this.notification.add(_t("The HTML file exceeds 5 MB."), { type: "danger" });
            return;
        }
        await this.orm.call("note.interactive.page", "save_page", [
            this.state.page.noteId,
            file.name,
            file.html,
            this.state.page.id,
        ]);
        await this.load();
    }
}

export const interactivePageEmbedding = {
    name: "interactivePage",
    Component: EmbeddedInteractivePage,
    getProps: (host) => ({ host, ...getEmbeddedProps(host) }),
};
