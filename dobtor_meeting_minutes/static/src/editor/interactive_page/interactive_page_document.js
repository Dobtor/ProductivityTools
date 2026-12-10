/** @odoo-module **/

/**
 * 把上傳的 HTML 包成 sandbox iframe 用的文件：最前面加上連線限制（CSP）與一小段程式
 * （回報高度、連結另開、跟著 Odoo 的深淺色）。
 *
 * 一律加在整份文件最前面，不去找 <head>：找的話，使用者的 <script> 放在 <head> 之前
 * （或註解裡放一個假的 <head>）就能在 CSP 生效前執行。HTML 解析器會把最前面的 <meta>
 * 放進隱含的 <head>，後面原本的 <html>／<head> 照常合併。
 */

// 不准連任何外部主機：頁面必須自帶樣式、程式與圖片（data:／blob:）
const CSP = [
    "default-src 'none'",
    "script-src 'unsafe-inline'",
    "style-src 'unsafe-inline'",
    "img-src data: blob:",
    "media-src data: blob:",
    "font-src data:",
    "form-action 'none'",
    "base-uri 'none'",
].join("; ");

function frameGuard(theme) {
    const doc = document;
    doc.documentElement.dataset.theme = theme;
    let last = 0;
    const post = () => {
        if (!doc.body) {
            return;
        }
        const style = getComputedStyle(doc.body);
        const height = Math.ceil(
            doc.body.getBoundingClientRect().height +
                parseFloat(style.marginTop) +
                parseFloat(style.marginBottom)
        );
        if (height !== last) {
            last = height;
            parent.postMessage({ interactivePage: "height", height }, "*");
        }
    };
    // 外層每次 load 都會問一次，答不出來就代表框內已被導到別的網址
    addEventListener("message", (ev) => {
        if (ev.source === parent && ev.data && ev.data.interactivePage === "ping") {
            parent.postMessage({ interactivePage: "pong" }, "*");
        }
    });
    addEventListener("DOMContentLoaded", () => {
        new ResizeObserver(post).observe(doc.body);
        post();
    });
    addEventListener("load", post);
    addEventListener(
        "click",
        (ev) => {
            const link = ev.target.closest && ev.target.closest("a[href]");
            if (!link) {
                return;
            }
            const href = link.getAttribute("href");
            if (href.startsWith("#")) {
                ev.preventDefault();
                const target = doc.getElementById(decodeURIComponent(href.slice(1)));
                if (target) {
                    target.scrollIntoView();
                }
            } else {
                link.target = "_blank";
                link.rel = "noopener noreferrer";
            }
        },
        true
    );
}

export function buildFrameDocument(html, theme = "light") {
    const guard = `(${frameGuard.toString()})(${JSON.stringify(theme)});`;
    const body = String(html || "").replace(/^﻿?\s*<!doctype[^>]*>/i, "");
    return (
        `<!DOCTYPE html><meta charset="utf-8">` +
        `<meta http-equiv="Content-Security-Policy" content="${CSP}">` +
        `<script>${guard}</script>${body}`
    );
}
