/** @odoo-module **/

/** 錄音中切到別的頁面／按新增：先提醒；選擇留下則錄音不中斷。 */
import { registry } from "@web/core/registry";

const stay = [
    {
        content: "跳出提醒，選擇留下",
        trigger: ".modal .modal-footer button.btn-danger",
        run() {
            document.querySelector(".modal .modal-footer button.btn-secondary").click();
        },
    },
    {
        content: "還在錄音",
        trigger: "body:not(:has(.modal)) .o_mm_recorder_bar .o_meeting_recorder.o_recording",
    },
];

registry.category("web_tour.tours").add("dobtor_meeting_recorder_leave_tour", {
    steps: () => [
        {
            trigger: ".o_mm_recorder_bar .o_recorder_btn",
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
        { content: "開始錄音", trigger: ".o_mm_recorder_bar .o_recorder_btn", run: "click" },
        {
            content: "切到別的選單",
            trigger: "body:has(.o_meeting_recorder.o_recording) .o_menu_sections .o_nav_entry:first",
            run: "click",
        },
        ...stay,
        { content: "按新增", trigger: ".o_form_button_create", run: "click" },
        ...stay,
        {
            content: "停止並離開",
            trigger: ".o_menu_sections .o_nav_entry:first",
            run: "click",
        },
        { trigger: ".modal .modal-footer button.btn-danger", run: "click" },
        { content: "已離開表單", trigger: ".o_list_view, .o_kanban_view", timeout: 20000 },
    ],
});
