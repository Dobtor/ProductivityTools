/** @odoo-module */

import { translatedTerms, translationLoaded } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { registerTemplateProcessor } from "@web/core/templates";
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";

/**
 * 前端的介面用語：專案→案件、任務→步驟、商機→諮詢。
 *
 * 對照表與伺服器端是同一份（models/land_terms.py，由 session_info 帶來），這裡只負責套用。
 * 只處理譯文與模板裡的文字，不碰記錄資料，也不掃描畫面。
 */
const terms = session.land_terms || null;
const pattern = terms && new RegExp(terms.pattern, "gi");
const tagAttributes = terms && new RegExp(terms.attributes, "g");
const cache = new Map();

function matchCase(source, target) {
    if (source.length > 1 && source === source.toUpperCase()) {
        return target.toUpperCase();
    }
    return /^[A-Z]/.test(source) ? target : target.toLowerCase();
}

function substitute(text) {
    return text.replace(pattern, (match, protectedText, chinese, english) => {
        if (chinese) {
            return terms.zh[chinese];
        }
        if (english) {
            const target = terms.en[english.toLowerCase()];
            return target ? matchCase(english, target) : english;
        }
        return protectedText.startsWith("<")
            ? protectedText.replace(tagAttributes, (_all, name, value) => name + substitute(value))
            : protectedText;
    });
}

/** @param {string} text 介面文字，不可以是使用者的資料 */
export function landTerm(text) {
    if (!terms || typeof text !== "string" || !text) {
        return text;
    }
    if (!cache.has(text)) {
        cache.set(text, substitute(text));
    }
    return cache.get(text);
}

if (terms) {
    // 1. 譯文：載入完成的那一刻一次換好，之後 _t() 與模板都直接取到地政用語。
    //    用存取子攔截，因為等待譯文的程式在「載入完成」之後會立刻執行，服務啟動後再換就太晚。
    let loaded = translatedTerms[translationLoaded];
    const convert = () => {
        for (const [source, translation] of Object.entries(translatedTerms)) {
            translatedTerms[source] = landTerm(translation);
        }
    };
    if (loaded) {
        convert();
    }
    Object.defineProperty(translatedTerms, translationLoaded, {
        configurable: true,
        get: () => loaded,
        set: (value) => {
            loaded = value;
            if (value) {
                convert();
            }
        },
    });
    // 2. 沒有譯文的文字（英文介面，或原文就是中文的模組，例如甘特圖）：查不到時換好再給
    Object.setPrototypeOf(
        translatedTerms,
        new Proxy(Object.prototype, {
            get(target, key, receiver) {
                if (typeof key !== "string" || key in target) {
                    return Reflect.get(target, key, receiver);
                }
                const replaced = landTerm(key);
                return replaced === key ? undefined : replaced;
            },
        })
    );

    // 3. 模板運算式裡直接寫的中文，例如 t-att-title="range ? '點擊修改專案日期' : ''"，不會經過 _t()
    const literal = /'[^']*'|"[^"]*"|`[^`]*`/g;
    const chinese = /[\u4e00-\u9fff]/;
    registerTemplateProcessor((doc) => {
        for (const element of doc.querySelectorAll("*")) {
            for (const attribute of element.attributes) {
                if (chinese.test(attribute.value) && /['"`]/.test(attribute.value)) {
                    attribute.value = attribute.value.replace(literal, (text) =>
                        chinese.test(text) ? landTerm(text) : text
                    );
                }
            }
        }
    });
}

/**
 * 4. 程式裡直接回傳的中文（沒有經過 _t()）。模組沒裝時找不到就略過。
 * [模組路徑, 類別, 方法或 getter]
 */
const PLAIN_TEXT = [
    ["@dobtor_project/components/gantt_view/gantt_renderer", "GanttRenderer", "getTaskStateLabel"],
    ["@dobtor_project/components/gantt_view/gantt_alt_views", "GanttAltView", "calendarTitle"],
];

function patchPlainText() {
    for (const [path, className, name] of PLAIN_TEXT) {
        const prototype = odoo.loader.modules.get(path)?.[className]?.prototype;
        const descriptor = prototype && Object.getOwnPropertyDescriptor(prototype, name);
        if (descriptor?.get) {
            patch(prototype, {
                get [name]() {
                    return landTerm(super[name]);
                },
            });
        } else if (descriptor) {
            patch(prototype, {
                [name]() {
                    return landTerm(super[name](...arguments));
                },
            });
        }
    }
}

// 服務啟動時所有模組都已載入，才找得到沒有列為相依的模組
registry.category("services").add("land_terms", {
    start() {
        if (terms) {
            patchPlainText();
        }
        return { replace: landTerm };
    },
});
