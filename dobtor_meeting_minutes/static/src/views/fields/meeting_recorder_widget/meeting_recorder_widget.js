/** @odoo-module */

import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { MeetingRecorder } from "@dobtor_meeting_minutes/components/meeting_recorder/meeting_recorder";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { Component, onWillUnmount, status, useState } from "@odoo/owl";

/**
 * MeetingRecorderWidget
 *
 * 可嵌入 form view 的錄音 widget。
 * 功能：
 * - 嵌入 MeetingRecorder 錄音元件
 * - 監聽 bus.bus 通知，辨識完成時自動 reload
 */
export class MeetingRecorderWidget extends Component {
    static template = "dobtor_meeting_minutes.MeetingRecorderWidget";
    static components = { MeetingRecorder };
    static props = {
        ...standardFieldProps,
    };

    setup() {
        this.busService = useService("bus_service");
        this.notification = useService("notification");
        this.recorder = null;
        this.state = useState({ progress: null }); // 錄音中的轉錄進度 { done, total }

        const listeners = {
            "note_recording/transcription_update": (payload) => this._onTranscriptionUpdate(payload),
            "note_recording/summary_update": (payload) => this._onSummaryUpdate(payload),
        };
        for (const [type, callback] of Object.entries(listeners)) {
            this.busService.subscribe(type, callback);
        }
        // 離開表單後要取消監聽，否則收到通知會去更新已關閉的表單而報錯
        onWillUnmount(() => {
            for (const [type, callback] of Object.entries(listeners)) {
                this.busService.unsubscribe(type, callback);
            }
        });
    }

    get noteId() {
        return this.props.record.resId;
    }

    get isReadonly() {
        // 錄音器不受底層 computed 欄位的 readonly 影響
        // 只有會議記錄鎖定時才禁用
        return this.props.record.data.is_locked || false;
    }

    get isMeeting() {
        return this.props.record.data.note_type === "meeting";
    }

    get progressText() {
        const { done, total } = this.state.progress;
        return _t("%(done)s of %(total)s uploaded parts transcribed", { done, total });
    }

    onRecorderReady(recorder) {
        this.recorder = recorder;
    }

    async onRecordingCreated() {
        // 先存下使用者正在編輯的內容，避免重新載入時被丟掉
        if ((await this.props.record.save()) && status(this) !== "destroyed") {
            await this._load();
        }
    }

    /**
     * 背景工作（轉錄、摘要）完成後更新畫面。
     * ★ 錄音中、上傳中，或使用者正在編輯時不重新載入 —— 會清掉還沒存的手記。
     *   不用補做：使用者存檔時，Odoo 會一併帶回最新資料。
     */
    async _refresh() {
        const root = this.props.record.model.root;
        if (this.recorder?.hasUnsavedAudio || (await root.isDirty())) {
            return;
        }
        if (status(this) !== "destroyed") {
            await this._load();
        }
    }

    /** 重新載入表單；載入途中使用者離開了就當沒這回事 */
    async _load() {
        try {
            await this.props.record.model.root.load();
        } catch (error) {
            if (status(this) !== "destroyed") {
                throw error;
            }
        }
    }

    async _onSummaryUpdate(payload) {
        if (payload.note_id !== this.noteId) {
            return;
        }
        if (payload.summary_state === "done") {
            this.notification.add(
                _t("Meeting summary generated successfully."),
                { type: "success" }
            );
        } else if (payload.summary_state === "error") {
            this.notification.add(
                _t("Summary generation failed."),
                { type: "danger", sticky: true }
            );
        }
        await this._refresh();
    }

    async _onTranscriptionUpdate(payload) {
        // 只處理當前 note 的通知
        if (payload.note_id !== this.noteId) {
            return;
        }

        this.state.progress = {
            done: payload.progress_done || 0,
            total: payload.progress_total || 0,
        };

        if (payload.state === "error") {
            const codeLabels = {
                config_error: _t("Configuration issue — please check Settings."),
                quota_exceeded: _t("Provider quota exceeded."),
                timeout: _t("Request timed out."),
                network_error: _t("Network error."),
                upload_failed: _t("Audio upload failed."),
                parse_error: _t("Unexpected response from provider."),
                http_error: _t("Provider returned an HTTP error."),
                stale_worker: _t("Processing was interrupted."),
                internal_error: _t("Internal error."),
            };
            const hint = codeLabels[payload.error_code] || _t("Transcription failed");
            const detail = payload.error_message || "";
            this.notification.add(
                detail || hint,
                { type: "danger", sticky: true, title: hint }
            );
        } else if (payload.transcript_state === "partial" && !this.recorder?.hasUnsavedAudio) {
            this.notification.add(
                _t("Some parts are not transcribed yet. See the Recordings tab."),
                { type: "warning" }
            );
        }
        // 全部轉完的提醒由後端統一送出（simple_notification），不在這裡重複

        await this._refresh();
    }
}

registry.category("fields").add("meeting_recorder_widget", {
    component: MeetingRecorderWidget,
    supportedTypes: ["integer"],
});
