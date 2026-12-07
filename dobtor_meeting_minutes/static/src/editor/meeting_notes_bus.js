/** @odoo-module **/

/**
 * 錄音列與編輯器之間的訊號（模組級單例）：錄音列按「📌 標記時間」→
 * 該會議記錄的手記編輯器在游標處插入時間標記。
 */
import { EventBus } from "@odoo/owl";

export const meetingNotesBus = new EventBus();

/** 時鐘時間 HH:MM（逐字稿交給 AI 時也用時鐘時間，兩邊才對得上） */
export function clockLabel(date = new Date()) {
    const pad = (n) => String(n).padStart(2, "0");
    return `[${pad(date.getHours())}:${pad(date.getMinutes())}]`;
}
