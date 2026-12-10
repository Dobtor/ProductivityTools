/** @odoo-module **/

import { registry } from "@web/core/registry";
import { stepUtils } from "@web_tour/tour_service/tour_utils";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const tours = registry.category("web_tour.tours");
const FRAME = ".o_field_html[name=memo] .o_interactive_page iframe";

const isolated = {
    content: "頁面程式有執行，且讀不到 Odoo、連不出去（高度 777 才算全部守住）",
    trigger: FRAME,
    async run() {
        for (let i = 0; i < 50; i++) {
            if (document.querySelector(FRAME)?.style.height === "777px") {
                return;
            }
            await wait(200);
        }
        throw new Error("frame height: " + document.querySelector(FRAME)?.style.height);
    },
};

tours.add("dobtor_interactive_page_run_tour", { steps: () => [isolated] });

tours.add("dobtor_interactive_page_readonly_tour", {
    steps: () => [
        isolated,
        {
            content: "沒有寫入權的人看不到「更換檔案」",
            trigger: ".o_field_html[name=memo] .o_interactive_page:not(:has(.o_interactive_page_replace))",
        },
    ],
});

tours.add("dobtor_interactive_page_blocked_tour", {
    steps: () => [
        {
            content: "頁面自行導到別的網址會被停掉",
            trigger: ".o_field_html[name=memo] .o_interactive_page .text-danger",
            timeout: 15000,
        },
    ],
});

tours.add("dobtor_interactive_page_insert_tour", {
    steps: () => [
        {
            content: "游標放進內容",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable p",
            run() {
                // 瀏覽器不讓程式開檔案視窗：改成直接塞一個檔案
                HTMLInputElement.prototype.click = function () {
                    const data = new DataTransfer();
                    data.items.add(
                        new File(
                            ["<!DOCTYPE html><body><script>document.title=1</" + "script><p>hi</p></body>"],
                            "demo.html",
                            { type: "text/html" }
                        )
                    );
                    this.files = data.files;
                    this.dispatchEvent(new Event("change"));
                };
            },
        },
        {
            content: "點進編輯區",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable p",
            run: "click",
        },
        {
            content: "輸入 /",
            trigger: ".o_field_html[name=memo] .odoo-editor-editable",
            async run(actions) {
                await actions.editor("/");
                this.anchor.dispatchEvent(
                    new InputEvent("input", { inputType: "insertText", data: "/" })
                );
            },
        },
        {
            content: "選「互動頁」",
            trigger: "div.o-we-powerbox .o-we-command:contains(Interactive Page), div.o-we-powerbox .o-we-command:contains(互動頁)",
            run: "click",
        },
        {
            content: "頁面已嵌入",
            trigger: FRAME,
        },
        ...stepUtils.saveForm(),
        {
            content: "存檔後仍在",
            trigger: FRAME,
        },
    ],
});
