/** @odoo-module **/

/**
 * 會議記錄「追蹤事項」列上的按鈕（context 用 parent.id）與會中結案視窗、
 * 「會議事項」分頁的客戶版事項表。資料由 tests/test_meeting_items.py 建好。
 */
import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("dobtor_meeting_items_tour", {
    steps: () => [
        {
            content: "開追蹤事項分頁",
            trigger: ".o_notebook a[name='meeting_tracking']",
            run: "click",
        },
        {
            content: "追蹤事項列出這個客戶進行中的待辦",
            trigger: ".o_field_widget[name='meeting_tracking_activity_ids'] td:contains(Tour tracked item)",
        },
        {
            content: "按該列的「結案」",
            trigger: ".o_field_widget[name='meeting_tracking_activity_ids'] .o_data_row:contains(Tour tracked item) button[name='action_meeting_item_update']:first",
            run: "click",
        },
        {
            content: "確認視窗帶入這筆待辦",
            trigger: ".modal .o_field_widget[name='activity_id']:contains(Tour tracked item)",
        },
        {
            content: "確認結案",
            trigger: ".modal button[name='action_confirm']",
            run: "click",
        },
        {
            content: "視窗關閉、結案的那筆從追蹤事項消失",
            trigger: "body:not(:has(.modal)) .o_field_widget[name='meeting_tracking_activity_ids']:not(:has(td:contains(Tour tracked item)))",
        },
        {
            content: "開會議事項分頁",
            trigger: ".o_notebook a[name='meeting_items']",
            run: "click",
        },
        {
            content: "客戶版事項表",
            trigger: ".o_field_widget[name='meeting_items_customer_html'] td:contains(Tour customer item)",
        },
    ],
});
