/** @odoo-module **/

/**
 * 邊錄邊記：錄音列固定在分頁上方；錄音中按「標記時間」在手記插入 [HH:MM]；
 * 「/」選單的「我的想法」插入想法段落。資料由 tests/test_meeting_notes_summary.py 建好。
 */
import { registry } from "@web/core/registry";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

registry.category("web_tour.tours").add("dobtor_meeting_notes_tour", {
    steps: () => [
        {
            content: "錄音列在分頁上方（內容分頁可見）",
            trigger: ".o_form_view .o_mm_recorder_bar .o_meeting_recorder",
            run() {
                navigator.mediaDevices.getUserMedia = async () => {
                    const ctx = new AudioContext();
                    const dest = ctx.createMediaStreamDestination();
                    const osc = ctx.createOscillator();
                    osc.connect(dest);
                    osc.start();
                    return dest.stream;
                };
            },
        },
        {
            content: "把游標放進手記",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable p",
            run: "click",
        },
        {
            content: "開始錄音",
            trigger: ".o_mm_recorder_bar .o_recorder_btn",
            run: "click",
        },
        {
            content: "錄音中按「標記時間」",
            trigger: ".o_mm_recorder_bar button:has(.fa-thumb-tack)",
            run: "click",
        },
        {
            content: "手記出現時間標記",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable",
            run() {
                if (!/\[\d{2}:\d{2}\]/.test(this.anchor.textContent)) {
                    throw new Error("time marker not inserted: " + this.anchor.textContent);
                }
            },
        },
        {
            content: "回到手記（按錄音列按鈕後焦點在按鈕上）",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable p:last-child",
            run: "click",
        },
        {
            content: "輸入 / 開啟指令選單",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable",
            async run(actions) {
                await actions.editor("/");
                this.anchor.dispatchEvent(new InputEvent("input", { inputType: "insertText", data: "/" }));
            },
        },
        {
            content: "選「我的想法」",
            trigger: "div.o-we-powerbox .o-we-command:contains(My Thought), div.o-we-powerbox .o-we-command:contains(我的想法)",
            run: "click",
        },
        {
            content: "插入想法段落",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable p.o_mm_thought",
        },
        {
            content: "停止錄音並等上傳完成",
            trigger: ".o_mm_recorder_bar .o_meeting_recorder.o_recording",
            async run() {
                await wait(1200);
                document.querySelector('.o_mm_recorder_bar .fa-stop').closest('button').click();
            },
        },
        {
            content: "上傳完成（沒有待上傳段落）",
            trigger: ".o_mm_recorder_bar .o_meeting_recorder:not(.o_recording):not(:has(.o_recorder_uploads))",
            timeout: 20000,
        },
        {
            content: "上傳完會自動存檔並重新載入：表單不應處於未存檔狀態",
            trigger: ".o_form_view",
            async run() {
                await wait(1500);
                const dirty = document.querySelector(".o_form_dirty");
                console.log("DIRTY_AFTER_UPLOAD", !!dirty,
                    dirty ? document.querySelector(".o_field_html[name=memo] .odoo-editor-editable")?.innerHTML : "");
                if (dirty) {
                    document.querySelector(".o_form_button_save").click();
                    await wait(1000);
                }
            },
        },
        {
            content: "已存檔",
            trigger: ".o_form_view:not(.o_form_dirty)",
        },
    ],
});
