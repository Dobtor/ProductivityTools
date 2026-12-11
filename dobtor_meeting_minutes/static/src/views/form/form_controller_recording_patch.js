/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";
import { confirmLeaveRecording } from "@dobtor_meeting_minutes/components/meeting_recorder/recording_guard";

// 同一個表單內換到別筆（上一筆／下一筆、新增、複製）不經過動作服務，要另外攔
patch(FormController.prototype, {
    async onPagerUpdate() {
        if (await confirmLeaveRecording()) {
            return super.onPagerUpdate(...arguments);
        }
    },
    async create() {
        if (await confirmLeaveRecording()) {
            return super.create(...arguments);
        }
    },
    async duplicateRecord() {
        if (await confirmLeaveRecording()) {
            return super.duplicateRecord(...arguments);
        }
    },
});
