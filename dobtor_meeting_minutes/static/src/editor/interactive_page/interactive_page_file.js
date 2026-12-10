/** @odoo-module **/

export const MAX_BYTES = 5 * 1024 * 1024;

/** 讓使用者選一個 HTML 檔，回傳 { name, html, size }；取消時不會有結果。 */
export function pickHtmlFile() {
    return new Promise((resolve, reject) => {
        const input = document.createElement("input");
        input.type = "file";
        input.accept = ".html,.htm,text/html";
        input.addEventListener("change", async () => {
            const file = input.files[0];
            if (!file) {
                return;
            }
            try {
                resolve({
                    name: file.name.replace(/\.html?$/i, ""),
                    size: file.size,
                    html: file.size > MAX_BYTES ? "" : await file.text(),
                });
            } catch (error) {
                reject(error);
            }
        });
        input.click();
    });
}
