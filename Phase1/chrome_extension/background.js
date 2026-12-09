// Collects tab / navigation events and forwards page events from content.js
// to the local logger. Events are batched and retried if the logger is down.
const ENDPOINT = "http://127.0.0.1:8765/event";
const MAX_BUFFER = 2000;
const VERSION = chrome.runtime.getManifest().version;

let buffer = [];
let flushTimer = null;
const lastUrl = new Map(); // tabId -> last logged url

function domainOf(url) {
  try { return new URL(url).hostname; } catch { return null; }
}

// Page type of a URL, ids masked so labels repeat across cases:
// /u/0/c/ODE5OTY4/a/ODky/details -> /u/#/c/{id}/a/{id}/details
function pagePath(url) {
  try {
    const p = new URL(url).pathname.split("/").filter(Boolean).map((seg) =>
      /^\d{1,3}$/.test(seg) ? "#"
      : (/^\d+$/.test(seg) || /^[0-9a-f-]{16,}$/i.test(seg) ||
         (/^[A-Za-z0-9_=-]{8,}$/.test(seg) && /\d/.test(seg))) ? "{id}" : seg);
    const path = "/" + p.join("/");
    return path.length > 60 ? path.slice(0, 60) + "…" : path;
  } catch { return null; }
}

function loggable(url) {
  // Skip internal pages like chrome://newtab or devtools.
  return !!url && /^(https?|file):/.test(url);
}

function queue(event) {
  event.timestamp_ms = event.timestamp_ms || Date.now();
  if (event.url) event.domain = domainOf(event.url);
  buffer.push(event);
  if (buffer.length > MAX_BUFFER) buffer.splice(0, buffer.length - MAX_BUFFER);
  if (!flushTimer) flushTimer = setTimeout(flush, 1000); // > double-click window, see onMessage
}

async function flush() {
  flushTimer = null;
  if (!buffer.length) return;
  const batch = buffer.splice(0, 200);
  try {
    const res = await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(batch),
    });
    if (!res.ok) throw new Error(res.status);
  } catch {
    buffer = batch.concat(buffer); // logger not running yet: keep and retry later
    return;
  }
  if (buffer.length) flushTimer = setTimeout(flush, 100);
}

function tabFields(tab) {
  return {
    tab_id: tab.id,
    browser_window_id: tab.windowId,
    url: tab.url || tab.pendingUrl || null,
    window_title: tab.title || null,
  };
}

// ---- tabs -----------------------------------------------------------------
chrome.tabs.onCreated.addListener((tab) => {
  queue({ event_type: "tab_open", activity: "Open tab", ...tabFields(tab),
          opener_tab_id: tab.openerTabId ?? null });
});

chrome.tabs.onActivated.addListener(async ({ tabId, windowId }) => {
  let tab = { id: tabId, windowId };
  try { tab = await chrome.tabs.get(tabId); } catch {}
  const d = domainOf(tab.url);
  queue({ event_type: "tab_activate",
          activity: d ? `Switch to tab on ${d}` : "Switch to tab",
          ...tabFields(tab) });
});

chrome.tabs.onRemoved.addListener((tabId, info) => {
  const url = lastUrl.get(tabId) || null;
  lastUrl.delete(tabId);
  queue({ event_type: "tab_close", activity: "Close tab", tab_id: tabId,
          browser_window_id: info.windowId, url,
          window_closing: info.isWindowClosing });
});

chrome.tabs.onUpdated.addListener((tabId, change, tab) => {
  // Title arrives after the navigation event; log it so tabs get readable names.
  if (change.title && loggable(tab.url)) {
    queue({ event_type: "page_title", activity: `Page loaded on ${domainOf(tab.url)}`,
            ...tabFields(tab) });
  }
});

// ---- navigation -----------------------------------------------------------
// transition_type tells *how* the page was reached: link, typed, reload,
// form_submit, auto_bookmark, generated (search from omnibox), ...
chrome.webNavigation.onCommitted.addListener((d) => {
  if (d.frameId !== 0 || !loggable(d.url)) return;
  lastUrl.set(d.tabId, d.url);
  queue({ event_type: "navigate", activity: `Navigate to ${pagePath(d.url)} on ${domainOf(d.url)}`,
          page_path: pagePath(d.url), tab_id: d.tabId, url: d.url, transition_type: d.transitionType,
          transition_qualifiers: (d.transitionQualifiers || []).join(",") || null });
});

// Single-page apps (Gmail, YouTube, React apps) change URL without a reload.
chrome.webNavigation.onHistoryStateUpdated.addListener((d) => {
  if (d.frameId !== 0 || !loggable(d.url) || lastUrl.get(d.tabId) === d.url) return;
  lastUrl.set(d.tabId, d.url);
  queue({ event_type: "navigate", activity: `Navigate to ${pagePath(d.url)} on ${domainOf(d.url)}`,
          page_path: pagePath(d.url), tab_id: d.tabId, url: d.url, transition_type: "history_state" });
});

// ---- page events from content.js -----------------------------------------
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg || !msg.event_type || !sender.tab) return;
  if (msg.event_type === "page_double_click") {
    // The page fires a normal click (detail=1) before the double-click: drop it.
    for (let i = buffer.length - 1; i >= 0; i--) {
      const b = buffer[i];
      if (b.event_type === "page_click" && b.tab_id === sender.tab.id &&
          b.element_selector === msg.element_selector && msg.timestamp_ms - b.timestamp_ms < 700) {
        buffer.splice(i, 1);
        break;
      }
    }
  }
  queue({ ...msg, tab_id: sender.tab.id, browser_window_id: sender.tab.windowId,
          frame_id: sender.frameId, window_title: sender.tab.title || null,
          url: msg.url || sender.url });
});

// ---- heartbeat: lets the desktop logger know the extension is active -----
function heartbeat() {
  queue({ event_type: "heartbeat", extension_version: VERSION });
}
chrome.alarms.create("heartbeat", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "heartbeat") heartbeat(); });
chrome.runtime.onStartup.addListener(heartbeat);
chrome.runtime.onInstalled.addListener(() => { heartbeat(); injectIntoOpenTabs(); });

// After installing or reloading the extension, pages that were already open
// still run the old (now disconnected) script. Put the current one in them,
// so tabs do not have to be refreshed by hand.
async function injectIntoOpenTabs() {
  const tabs = await chrome.tabs.query({ url: ["http://*/*", "https://*/*", "file:///*"] });
  for (const tab of tabs) {
    try {
      await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ["content.js"] });
    } catch {
      // Chrome Web Store, PDF viewer and other protected pages refuse scripts.
    }
  }
}
heartbeat();
