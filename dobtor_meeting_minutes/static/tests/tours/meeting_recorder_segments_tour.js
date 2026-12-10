/** @odoo-module **/

/**
 * 錄音分段上傳的端到端驗證（tests/test_recording_upload.py 建好會議記錄）。
 *
 * 無頭瀏覽器沒有麥克風：用 WebAudio 產生的音訊串流替代 getUserMedia，
 * 並把每段長度縮成 2 秒，錄約 5 秒 → 應自動切出至少 3 段、逐段上傳，
 * 停止後重新載入、錄音清單出現各段。
 */
import { registry } from "@web/core/registry";
import { MeetingRecorder } from "@dobtor_meeting_minutes/components/meeting_recorder/meeting_recorder";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

registry.category("web_tour.tours").add("dobtor_meeting_recorder_segments_tour", {
    steps: () => [
        {
            content: "準備假麥克風與短分段",
            trigger: ".o_form_view .o_notebook",
            run() {
                MeetingRecorder.SEGMENT_SECONDS = 2;
                navigator.mediaDevices.getUserMedia = async () => {
                    const ctx = new AudioContext();
                    const osc = ctx.createOscillator();
                    const dest = ctx.createMediaStreamDestination();
                    osc.connect(dest);
                    osc.start();
                    return dest.stream;
                };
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
            content: "錄音中，約 5 秒後停止",
            trigger: ".o_meeting_recorder.o_recording",
            async run() {
                await wait(5200);
                document.querySelector('.o_meeting_recorder .fa-stop').closest('button').click();
            },
        },
        {
            content: "展開各段明細",
            trigger: ".o_mm_recording_details summary",
            run: "click",
            timeout: 30000,
        },
        {
            content: "全部上傳完成並重新載入：錄音清單至少 3 段",
            trigger: ".o_field_widget[name=recording_ids] .o_data_row:nth-child(3)",
            timeout: 30000,
        },
        {
            content: "沒有待上傳或失敗的段落",
            trigger: ".o_meeting_recorder:not(:has(.o_recorder_uploads))",
        },
    ],
});
