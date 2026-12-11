/** @odoo-module **/

/**
 * 錄音中離開頁面的防護（模組級單例）。
 *
 * 瀏覽器的 beforeunload 只管關分頁／重新整理；在 Odoo 裡切頁面、換上一筆下一筆、按「新增」
 * 都會拆掉錄音元件、錄音直接結束。這些路徑都先經過 confirmLeaveRecording()。
 */
const recorders = new Set();

export function registerRecorder(recorder) {
    recorders.add(recorder);
    return () => recorders.delete(recorder);
}

/** 可以離開回傳 true；使用者選擇留下回傳 false */
export async function confirmLeaveRecording() {
    for (const recorder of [...recorders]) {
        if (!(await recorder.confirmLeave())) {
            return false;
        }
    }
    return true;
}
