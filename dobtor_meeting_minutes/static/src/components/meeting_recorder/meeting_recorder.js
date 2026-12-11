/** @odoo-module */

import { Component, useState, onWillUnmount, status } from "@odoo/owl";
import { useBus, useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";
import { router } from "@web/core/browser/router";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { confirmLeaveRecording, registerRecorder } from "@dobtor_meeting_minutes/components/meeting_recorder/recording_guard";
import { meetingNotesBus } from "@dobtor_meeting_minutes/editor/meeting_notes_bus";

const UPLOAD_URL = "/meeting_minutes/recording/upload";

/**
 * MeetingRecorder 組件：瀏覽器端錄音
 *
 * - 錄音時每 SEGMENT_SECONDS 秒自動切一段、背景上傳（每段都是完整可播放的檔案），
 *   停止時只剩最後一段要傳。單次請求小，不會撞到 Cloudflare / Odoo 的請求大小上限。
 * - 以 multipart 直接上傳原始音檔（不轉 base64），顯示上傳進度。
 * - 上傳失敗自動重試；仍失敗的段落保留在頁面上，可「重試」或「下載錄音檔」，不會遺失。
 * - 有錄音或尚未上傳完成的段落時，離開頁面會先提醒。
 */
export class MeetingRecorder extends Component {
    static template = "dobtor_meeting_minutes.MeetingRecorder";
    static props = {
        noteId: { type: Number },
        readonly: { type: Boolean, optional: true },
        onRecordingCreated: { type: Function, optional: true },
        onReady: { type: Function, optional: true },
    };
    static defaultProps = {
        readonly: false,
    };

    // 整場錄音時長上限（秒）。每段上傳的長度由 SEGMENT_SECONDS 控制，遠低於後端單檔上限。
    static MAX_DURATION = 4 * 3600;
    static SEGMENT_SECONDS = 600; // 10 分鐘一段
    static BITRATE = 48000; // 語音轉逐字稿 48 kbps 已足夠，10 分鐘約 3.6 MB
    static MAX_ATTEMPTS = 3;
    static UPLOAD_TIMEOUT_MS = 10 * 60 * 1000;

    setup() {
        this.notification = useService("notification");
        this.dialog = useService("dialog");

        const { supported, reason } = this._checkSupport();
        this.state = useState({
            status: "idle", // idle | recording | paused
            duration: 0,
            error: null,
            supported,
            supportReason: reason,
            // 上傳佇列：{ key, label, blob, format, start, end, duration, status, progress, attempts, error }
            //   status: queued | uploading | done | failed
            segments: [],
        });

        this.stream = null;
        this.mediaRecorder = null;
        this.timerInterval = null;
        this.recordStartTime = null;
        this.pausedDuration = 0;
        this.pauseStartTime = null;
        this.segmentIndex = 0;
        this.segmentStart = null; // 本段開始時間
        this.segmentActiveMs = 0; // 本段已錄（不含暫停）的毫秒數
        this.segmentResumeAt = null;
        this.uploading = false;
        this.uploadedSinceIdle = 0;
        this.stoppingCount = 0; // 已呼叫 stop()、onstop 還沒回來的段數

        this._onBeforeUnload = (ev) => {
            if (this.hasUnsavedAudio) {
                ev.preventDefault();
                ev.returnValue = "";
            }
        };
        window.addEventListener("beforeunload", this._onBeforeUnload);
        this.props.onReady?.(this);

        this.leavePromise = null;
        const unregister = registerRecorder(this);
        // 在 Odoo 裡切到別的頁面前（選單、麵包屑、上一頁、智慧按鈕…）
        useBus(this.env.bus, "CLEAR-UNCOMMITTED-CHANGES", ({ detail: callbacks }) => {
            if (this.hasUnsavedAudio) {
                callbacks.push(confirmLeaveRecording);
            }
        });

        onWillUnmount(() => {
            unregister();
            this._cleanup();
        });
    }

    // ===== 狀態 =====
    get hasUnsavedAudio() {
        return (
            this.state.status !== "idle" ||
            this.stoppingCount > 0 ||
            this.state.segments.some((s) => s.status !== "done")
        );
    }

    get pendingSegments() {
        return this.state.segments.filter((s) => s.status !== "done");
    }

    get failedSegments() {
        return this.state.segments.filter((s) => s.status === "failed");
    }

    get uploadingSegment() {
        return this.state.segments.find((s) => s.status === "uploading");
    }

    get queuedCount() {
        return this.state.segments.filter((s) => s.status === "queued" || s.status === "uploading").length;
    }

    /** 在「內容」分頁的手記游標處插入目前時間（邊錄邊記用） */
    insertTimeMarker() {
        meetingNotesBus.trigger("INSERT_TIME", { noteId: this.props.noteId });
    }

    // ===== 離開頁面前先提醒 =====
    /** 可以離開回傳 true。錄音中：問要不要停止；停止後等最後一段上傳完才放行。 */
    confirmLeave() {
        if (!this.hasUnsavedAudio) {
            return Promise.resolve(true);
        }
        if (!this.leavePromise) {
            this.leavePromise = this._askLeave().finally(() => (this.leavePromise = null));
        }
        return this.leavePromise;
    }

    async _askLeave() {
        // 瀏覽器「上一頁」時 Odoo 會鎖住整頁點擊，等動作完成才放開 —— 不解開，對話框按不到；
        // 選擇留下時動作不會完成，也就永遠鎖住
        const unlock = () => (document.body.style.pointerEvents = "auto");
        unlock();
        const recording = this.state.status !== "idle";
        const leave = await new Promise((resolve) => {
            this.dialog.add(
                ConfirmationDialog,
                {
                    title: recording ? _t("Still recording") : _t("Recording not uploaded yet"),
                    body: recording
                        ? _t("Leaving this page stops the recording, and the rest of the meeting will not be recorded. To look something up, open it in another browser tab.")
                        : _t("Part of the recording has not been uploaded yet and would be lost if you leave now."),
                    confirmLabel: recording ? _t("Stop recording and leave") : _t("Leave anyway"),
                    confirmClass: "btn-danger",
                    cancelLabel: recording ? _t("Stay and keep recording") : _t("Stay"),
                    confirm: async () => resolve(recording ? await this._stopAndUpload() : true),
                    cancel: () => resolve(false),
                },
                { onClose: () => resolve(false) }
            );
        });
        if (!leave) {
            unlock();
            // 「上一頁」已經改了網址，留下來就改回這份會議記錄
            if (this.routerState && JSON.stringify(router.current) !== JSON.stringify(this.routerState)) {
                router.pushState({ ...this.routerState }, { replace: true, sync: true });
            }
        }
        return leave;
    }

    /** 停止錄音並等各段上傳完；有段落上傳失敗就留在頁面（可重試或下載），不放行 */
    async _stopAndUpload() {
        this.leaving = true; // 正要離開：上傳完不必再存檔、重新載入這個表單
        this.stopRecording();
        while (this.stoppingCount || this.uploading || this.queuedCount) {
            await new Promise((r) => setTimeout(r, 200));
        }
        if (this.failedSegments.length) {
            this.leaving = false;
            this.notification.add(
                _t("Some parts could not be uploaded, so you are still on this page. Retry, or download the file first."),
                { type: "danger", sticky: true }
            );
            return false;
        }
        return true;
    }

    dismissError() {
        this.state.error = null;
    }

    // ===== 瀏覽器支援檢查 =====
    _checkSupport() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            return {
                supported: false,
                reason: _t("Your browser does not expose microphone APIs (requires HTTPS and a modern browser)."),
            };
        }
        if (!window.MediaRecorder) {
            return {
                supported: false,
                reason: _t("MediaRecorder API is not available in this browser."),
            };
        }
        const anyFormat = [
            "audio/webm;codecs=opus", "audio/webm",
            "audio/mp4", "audio/ogg;codecs=opus",
        ].some((t) => {
            try { return MediaRecorder.isTypeSupported(t); }
            catch { return false; }
        });
        if (!anyFormat) {
            return {
                supported: false,
                reason: _t("No compatible audio format available in this browser."),
            };
        }
        return { supported: true, reason: null };
    }

    // ===== 上傳既有音檔 =====
    async onFileSelected(ev) {
        const file = ev.target.files && ev.target.files[0];
        ev.target.value = "";
        if (!file) return;

        const ALLOWED_TYPES = ["audio/", "video/webm"];
        if (!ALLOWED_TYPES.some((t) => file.type.startsWith(t))) {
            this.state.error = _t("Please select an audio file.");
            return;
        }
        const MAX = 95 * 1024 * 1024;
        if (file.size > MAX) {
            this.state.error = _t(
                "File too large (%(size)s MB). Files up to 95 MB can be uploaded; please split longer recordings into parts and upload each part.",
                { size: (file.size / 1048576).toFixed(0) }
            );
            return;
        }
        const now = new Date();
        this._enqueue({
            blob: file,
            label: file.name,
            format: this._getFileExtension(file.type) || (file.name.split(".").pop() || "webm"),
            start: now,
            end: now,
            duration: 0,
        });
    }

    // ===== 錄音控制 =====
    async startRecording() {
        if (!this.state.supported) {
            this.notification.add(_t("Your browser does not support audio recording."), { type: "danger" });
            return;
        }
        try {
            this.stream = await navigator.mediaDevices.getUserMedia({
                audio: { echoCancellation: true, noiseSuppression: true, sampleRate: 44100 },
            });
        } catch (err) {
            console.error("getUserMedia error:", err);
            if (err.name === "NotAllowedError") {
                this.state.error = _t("Microphone access denied. Please allow microphone access in your browser settings.");
            } else {
                this.state.error = _t("Failed to access microphone: ") + err.message;
            }
            return;
        }
        this.recordStartTime = new Date();
        this.pausedDuration = 0;
        this.segmentIndex = 0;
        this.state.error = null;
        this.routerState = { ...router.current };
        this._startSegment();
        this.state.status = "recording";
        this._startTimer();
    }

    /** 在同一個麥克風串流上開一個新的 MediaRecorder（＝新的一段，獨立完整的檔案） */
    _startSegment() {
        const mimeType = this._getBestMimeType();
        const recorder = new MediaRecorder(this.stream, {
            mimeType,
            audioBitsPerSecond: MeetingRecorder.BITRATE,
        });
        const chunks = [];
        const index = ++this.segmentIndex;
        const start = new Date();
        recorder.ondataavailable = (event) => {
            if (event.data.size > 0) {
                chunks.push(event.data);
            }
        };
        recorder.onstop = () => {
            this.stoppingCount--;
            const type = recorder.mimeType || mimeType || "audio/webm";
            const blob = new Blob(chunks, { type });
            if (!blob.size) {
                this._pumpQueue(); // 剛切完就停止：這段是空的，但整場仍要收尾
                return;
            }
            this._enqueue({
                blob,
                label: _t("Part %(index)s", { index }),
                format: this._getFileExtension(type),
                start,
                end: recorder._endedAt || new Date(),
                duration: Math.round((recorder._activeMs || 0) / 1000),
                more: Boolean(recorder._more), // 錄音還在繼續，後面還有段落
            });
        };
        recorder.onerror = (event) => {
            console.error("MediaRecorder error:", event.error);
            this.state.error = event.error?.message || _t("Recording error");
        };
        recorder.start(1000);
        this.mediaRecorder = recorder;
        this.segmentStart = start;
        this.segmentActiveMs = 0;
        this.segmentResumeAt = new Date();
    }

    /** 結束目前這一段（onstop 會把它放進上傳佇列） */
    _endSegment() {
        const recorder = this.mediaRecorder;
        if (!recorder || recorder.state === "inactive") {
            return;
        }
        if (this.segmentResumeAt) {
            this.segmentActiveMs += new Date() - this.segmentResumeAt;
            this.segmentResumeAt = null;
        }
        recorder._activeMs = this.segmentActiveMs;
        recorder._endedAt = new Date();
        this.stoppingCount++;
        recorder.stop();
    }

    _rotateSegment() {
        this.mediaRecorder._more = true;
        this._endSegment();
        this._startSegment();
    }

    pauseRecording() {
        if (this.mediaRecorder && this.state.status === "recording") {
            this.mediaRecorder.pause();
            if (this.segmentResumeAt) {
                this.segmentActiveMs += new Date() - this.segmentResumeAt;
                this.segmentResumeAt = null;
            }
            this.state.status = "paused";
            this.pauseStartTime = new Date();
            this._stopTimer();
        }
    }

    resumeRecording() {
        if (this.mediaRecorder && this.state.status === "paused") {
            this.mediaRecorder.resume();
            this.segmentResumeAt = new Date();
            this.state.status = "recording";
            if (this.pauseStartTime) {
                this.pausedDuration += new Date() - this.pauseStartTime;
                this.pauseStartTime = null;
            }
            this._startTimer();
        }
    }

    stopRecording() {
        if (this.state.status === "idle") {
            return;
        }
        this._stopTimer();
        this._endSegment();
        if (this.stream) {
            this.stream.getTracks().forEach((track) => track.stop());
            this.stream = null;
        }
        this.mediaRecorder = null;
        this.state.status = "idle";
        this.state.duration = 0;
        this.pauseStartTime = null;
    }

    // ===== 上傳佇列 =====
    _enqueue(segment) {
        this.state.segments.push({
            key: `${Date.now()}-${Math.random()}`,
            status: "queued",
            progress: 0,
            attempts: 0,
            error: null,
            noteId: this.props.noteId, // 上傳前換到別筆，也要存回錄音當下的這份
            ...segment,
        });
        this._pumpQueue();
    }

    async _pumpQueue() {
        if (this.uploading) {
            return;
        }
        this.uploading = true;
        try {
            let segment;
            while ((segment = this.state.segments.find((s) => s.status === "queued"))) {
                await this._uploadWithRetry(segment);
            }
        } finally {
            this.uploading = false;
        }
        // 錄音中不重新載入表單（會打斷使用者編輯、也可能重建本元件而遺失錄音狀態）；
        // 停止錄音、全部上傳完才重新載入一次
        if (this.uploadedSinceIdle && !this.queuedCount && !this.stoppingCount && this.state.status === "idle") {
            const count = this.uploadedSinceIdle;
            this.uploadedSinceIdle = 0;
            try {
                // 告訴伺服器這場錄完了：全部轉錄完才會發「逐字稿已完成」的提醒
                // 不用 orm service：離開頁面後元件已拆掉，service 呼叫會被擋下
                await rpc("/web/dataset/call_kw/note.note/recording_session_finished", {
                    model: "note.note", method: "recording_session_finished",
                    args: [this.props.noteId], kwargs: {},
                }, { silent: true });
            } catch (err) {
                console.warn("recording_session_finished failed:", err);
            }
            if (this.leaving || status(this) === "destroyed") {
                return; // 已離開這個表單：不可再存檔／重新載入它
            }
            this.notification.add(
                _t("%(count)s recording part(s) uploaded.", { count }),
                { type: "success" }
            );
            if (this.props.onRecordingCreated) {
                await this.props.onRecordingCreated();
            }
        }
    }

    async _uploadWithRetry(segment) {
        while (segment.attempts < MeetingRecorder.MAX_ATTEMPTS) {
            segment.attempts++;
            segment.status = "uploading";
            segment.progress = 0;
            try {
                await this._upload(segment);
                segment.status = "done";
                segment.blob = null; // 釋放記憶體
                segment.error = null;
                this.uploadedSinceIdle++;
                return;
            } catch (err) {
                console.warn("Recording upload failed (will retry or keep the file for download):", err);
                segment.error = err.message || String(err);
                if (err.fatal) {
                    break;
                }
                await new Promise((r) => setTimeout(r, 3000 * segment.attempts));
            }
        }
        segment.status = "failed";
    }

    _upload(segment) {
        return new Promise((resolve, reject) => {
            const form = new FormData();
            form.append("csrf_token", odoo.csrf_token);
            form.append("note_id", String(segment.noteId));
            form.append("duration", String(segment.duration || 0));
            form.append("file_format", segment.format || "webm");
            form.append("record_start", segment.start.toISOString());
            form.append("record_end", segment.end.toISOString());
            if (segment.more) {
                form.append("more", "1");
            }
            form.append("audio", segment.blob, `recording.${segment.format || "webm"}`);

            const xhr = new XMLHttpRequest();
            xhr.open("POST", UPLOAD_URL);
            xhr.timeout = MeetingRecorder.UPLOAD_TIMEOUT_MS;
            xhr.upload.addEventListener("progress", (ev) => {
                if (ev.lengthComputable) {
                    segment.progress = Math.round((ev.loaded / ev.total) * 100);
                }
            });
            xhr.addEventListener("load", () => {
                let body = null;
                try { body = JSON.parse(xhr.responseText); } catch { /* 非 JSON（代理伺服器的錯誤頁） */ }
                if (xhr.status === 200 && body && !body.error) {
                    resolve(body);
                    return;
                }
                const error = new Error(
                    (body && body.error) ||
                    (xhr.status === 413
                        ? _t("The file is too large for the server to accept.")
                        : _t("Upload failed (HTTP %(status)s).", { status: xhr.status }))
                );
                // 4xx（權限、檔案太大、會議記錄鎖定等）重試也不會成功
                error.fatal = xhr.status >= 400 && xhr.status < 500;
                reject(error);
            });
            xhr.addEventListener("error", () => reject(new Error(_t("Network connection was interrupted."))));
            xhr.addEventListener("timeout", () => reject(new Error(_t("Upload timed out."))));
            xhr.send(form);
        });
    }

    retrySegment(segment) {
        segment.status = "queued";
        segment.attempts = 0;
        segment.error = null;
        this._pumpQueue();
    }

    retryAllFailed() {
        for (const segment of this.failedSegments) {
            segment.status = "queued";
            segment.attempts = 0;
            segment.error = null;
        }
        this._pumpQueue();
    }

    downloadSegment(segment) {
        if (!segment.blob) {
            return;
        }
        const url = URL.createObjectURL(segment.blob);
        const a = document.createElement("a");
        const stamp = segment.start.toISOString().replace(/[:.]/g, "-").slice(0, 19);
        a.href = url;
        a.download = `meeting_${this.props.noteId}_${stamp}.${segment.format || "webm"}`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60000);
    }

    discardSegment(segment) {
        this.dialog.add(ConfirmationDialog, {
            body: _t("Discard this part of the recording? It has not been uploaded and cannot be recovered unless you downloaded it."),
            confirmLabel: _t("Discard"),
            confirm: () => {
                const idx = this.state.segments.indexOf(segment);
                if (idx >= 0) {
                    this.state.segments.splice(idx, 1);
                }
            },
            cancel: () => {},
        });
    }

    // ===== 格式處理 =====
    _getBestMimeType() {
        const types = [
            "audio/webm;codecs=opus",
            "audio/webm",
            "audio/mp4",
            "audio/ogg;codecs=opus",
        ];
        for (const type of types) {
            if (MediaRecorder.isTypeSupported(type)) {
                return type;
            }
        }
        return "";
    }

    _getFileExtension(mimeType) {
        if (!mimeType) return "";
        if (mimeType.includes("webm")) return "webm";
        if (mimeType.includes("mp4") || mimeType.includes("m4a")) return "mp4";
        if (mimeType.includes("ogg")) return "ogg";
        if (mimeType.includes("mpeg") || mimeType.includes("mp3")) return "mp3";
        if (mimeType.includes("wav")) return "wav";
        return "";
    }

    // ===== 計時器 =====
    _startTimer() {
        this.timerInterval = setInterval(() => {
            const now = new Date();
            const elapsed = now - this.recordStartTime - this.pausedDuration;
            this.state.duration = Math.floor(elapsed / 1000);

            if (this.state.duration >= MeetingRecorder.MAX_DURATION) {
                this.notification.add(
                    _t("Maximum recording duration reached. Recording stopped automatically."),
                    { type: "warning" }
                );
                this.stopRecording();
                return;
            }
            // 本段錄滿就切下一段（暫停期間計時器不跑，不會切）
            const segmentMs = this.segmentActiveMs + (this.segmentResumeAt ? now - this.segmentResumeAt : 0);
            if (segmentMs >= MeetingRecorder.SEGMENT_SECONDS * 1000) {
                this._rotateSegment();
            }
        }, 500);
    }

    _stopTimer() {
        if (this.timerInterval) {
            clearInterval(this.timerInterval);
            this.timerInterval = null;
        }
    }

    get formattedDuration() {
        const total = this.state.duration;
        const hours = Math.floor(total / 3600);
        const minutes = Math.floor((total % 3600) / 60);
        const seconds = total % 60;
        const pad = (n) => String(n).padStart(2, "0");
        if (hours > 0) {
            return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
        }
        return `${pad(minutes)}:${pad(seconds)}`;
    }

    formatSize(bytes) {
        return `${(bytes / 1048576).toFixed(1)} MB`;
    }

    /** 元件被拆掉（沒經過上面的提醒）：照正常流程停止，並盡量傳完最後一段 */
    async _cleanup() {
        this.stopRecording();
        this._stopTimer();
        if (this.stream) {
            this.stream.getTracks().forEach((track) => track.stop());
            this.stream = null;
        }
        // 還在上傳時，關分頁仍要提醒；傳完才拿掉
        while (this.stoppingCount || this.uploading || this.queuedCount) {
            await new Promise((r) => setTimeout(r, 500));
        }
        window.removeEventListener("beforeunload", this._onBeforeUnload);
    }
}
