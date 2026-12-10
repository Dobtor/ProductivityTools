/** @odoo-module **/

/**
 * 上傳失敗時錄音不遺失：網路中斷 → 自動重試 3 次仍失敗 → 顯示「重試／下載」，
 * 網路恢復後按「全部重試」即上傳成功。
 */
import { registry } from "@web/core/registry";
import { MeetingRecorder } from "@dobtor_meeting_minutes/components/meeting_recorder/meeting_recorder";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let offline = false;

registry.category("web_tour.tours").add("dobtor_meeting_recorder_failure_tour", {
    steps: () => [
        {
            content: "假麥克風、讓錄音上傳斷線",
            trigger: ".o_form_view .o_notebook",
            run() {
                navigator.mediaDevices.getUserMedia = async () => {
                    const ctx = new AudioContext();
                    const osc = ctx.createOscillator();
                    const dest = ctx.createMediaStreamDestination();
                    osc.connect(dest);
                    osc.start();
                    return dest.stream;
                };
                const send = XMLHttpRequest.prototype.send;
                const open = XMLHttpRequest.prototype.open;
                XMLHttpRequest.prototype.open = function (method, url, ...rest) {
                    this._isRecordingUpload = String(url).includes("/meeting_minutes/recording/upload");
                    return open.call(this, method, url, ...rest);
                };
                XMLHttpRequest.prototype.send = function (...args) {
                    if (offline && this._isRecordingUpload) {
                        setTimeout(() => this.dispatchEvent(new Event("error")), 10);
                        return;
                    }
                    return send.apply(this, args);
                };
                offline = true;
                MeetingRecorder.MAX_ATTEMPTS = 2;
            },
        },
        {
            content: "切到錄音分頁",
            trigger: ".o_notebook .nav-link:contains(Recordings), .o_notebook .nav-link:contains(錄音)",
            run: "click",
        },
        {
            content: "開始錄音",
            trigger: ".o_meeting_recorder .o_recorder_btn",
            run: "click",
        },
        {
            content: "錄 1.5 秒後停止",
            trigger: ".o_meeting_recorder.o_recording",
            async run() {
                await wait(1500);
                document.querySelector('.o_meeting_recorder .fa-stop').closest('button').click();
            },
        },
        {
            content: "重試後仍失敗：顯示下載與重試按鈕（錄音保留在頁面上）",
            trigger: '.o_recorder_uploads button:has(.fa-download)',
            timeout: 20000,
        },
        {
            content: "網路恢復，全部重試",
            trigger: ".o_recorder_uploads button:contains(Retry all), .o_recorder_uploads button:contains(全部重試)",
            run() {
                offline = false;
                this.anchor.click();
            },
        },
        {
            content: "展開各段明細",
            trigger: ".o_mm_recording_details summary",
            run: "click",
            timeout: 30000,
        },
        {
            content: "上傳成功、清單出現錄音",
            trigger: ".o_field_widget[name=recording_ids] .o_data_row",
            timeout: 20000,
        },
        {
            content: "沒有待上傳的段落",
            trigger: ".o_meeting_recorder:not(:has(.o_recorder_uploads))",
        },
    ],
});
