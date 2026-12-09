// Runs in every page. Reports clicks, form submits and field changes with a
// description of the element. Never sends what was typed or any field value.
(() => {
  // Injected twice (manifest + re-injection after an extension reload): run once per page.
  // An earlier copy only counts if it is still connected to the extension.
  const prev = window.__pmActivityLogger;
  if (prev && prev.alive()) return;
  window.__pmActivityLogger = { alive: () => { try { return !!chrome.runtime.id; } catch { return false; } } };

  const INTERACTIVE =
    "a,button,input,select,textarea,summary,label,option," +
    "[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox]," +
    "[role=radio],[role=option],[role=switch],[role=treeitem],[onclick],[contenteditable=true]";

  const clip = (s, n = 100) => {
    if (!s) return null;
    s = String(s).replace(/\s+/g, " ").trim();
    return s ? s.slice(0, n) : null;
  };

  function fieldLabel(el) {
    if (el.labels && el.labels.length) return clip(el.labels[0].innerText);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const ref = document.getElementById(by.split(" ")[0]);
      if (ref) return clip(ref.innerText);
    }
    return null;
  }

  function cssPath(el) {
    const parts = [];
    for (let n = el; n && n.nodeType === 1 && parts.length < 5; n = n.parentElement) {
      let part = n.tagName.toLowerCase();
      if (n.id) { parts.unshift(`${part}#${n.id}`); break; }
      const parent = n.parentElement;
      if (parent) {
        const same = [...parent.children].filter((c) => c.tagName === n.tagName);
        if (same.length > 1) part += `:nth-of-type(${same.indexOf(n) + 1})`;
      }
      parts.unshift(part);
    }
    return parts.join(" > ");
  }

  function describe(el) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase() || null;
    const isField = tag === "input" || tag === "textarea" || el.isContentEditable;
    // Visible text of buttons/links is fine; text inside fields is user data.
    const text = isField ? null : clip(el.innerText || el.textContent);
    const name =
      clip(el.getAttribute("aria-label")) ||
      fieldLabel(el) ||
      (type === "submit" || type === "button" ? clip(el.value) : null) ||
      text ||
      clip(el.getAttribute("title")) ||
      clip(el.getAttribute("placeholder")) ||
      clip(el.getAttribute("alt")) ||
      clip(el.getAttribute("name"));
    return {
      element_name: name,
      element_type: el.getAttribute("role") || (type ? `${tag}:${type}` : tag),
      element_tag: tag,
      element_id: el.id || null,
      element_field_name: el.getAttribute("name") || null,
      element_class: clip(el.className && typeof el.className === "string"
        ? el.className.split(/\s+/).slice(0, 3).join(" ") : null),
      element_href: tag === "a" ? clip(el.href, 300) : null,
      element_selector: cssPath(el),
    };
  }

  function kindOf(info) {
    const t = info.element_type;
    if (t === "a" || t === "link") return "link";
    if (t.startsWith("input:checkbox") || t === "checkbox") return "checkbox";
    if (t.startsWith("input:radio") || t === "radio") return "radio";
    if (/^input:(submit|button|reset|image)$/.test(t)) return "button";
    if (t.startsWith("input") || t === "textarea") return "field";
    if (t === "select") return "dropdown";
    if (t.includes("button") || t === "summary") return "button";
    if (t === "tab" || t === "menuitem" || t === "option") return t;
    return "element";
  }

  // Same rules as logger/labels.py: activity labels must repeat across cases,
  // so numbers become "#", names are cut to 40 chars, and anything longer than
  // 60 chars is content (an article title, a message), not a control label.
  function labelName(name) {
    if (!name || name.length > 60) return null;
    name = name.replace(/\d+/g, "#");
    return name.length > 40 ? name.slice(0, 40).trimEnd() + "…" : name;
  }

  function activityLabel(kind, info) {
    const n = kind === "element" ? null : labelName(info.element_name);
    return n ? `${kind} '${n}'` : kind;
  }

  // Clicks on plain page content (text, images, empty space): keep only short
  // aria-label/title as context, never the text itself.
  function contentInfo(el) {
    const info = describe(el);
    const short = clip(el.getAttribute("aria-label") || el.getAttribute("title"), 40);
    info.element_name = short;
    return info;
  }

  function send(event) {
    try {
      chrome.runtime.sendMessage({ ...event, url: location.href, timestamp_ms: Date.now() });
    } catch {
      // Extension was reloaded; this page's old content script is orphaned.
    }
  }

  const host = location.hostname;

  // A bug in describing one element must not silence logging for the whole page.
  const safe = (fn) => (e) => { try { fn(e); } catch (err) { send({ event_type: "extension_error", activity: "Extension error", error: String(err).slice(0, 200) }); } };

  document.addEventListener("click", safe((e) => {
    if (!e.isTrusted || !(e.target instanceof Element)) return;
    const el = e.target.closest(INTERACTIVE);
    const info = el ? describe(el) : contentInfo(e.target);
    const kind = el ? kindOf(info) : "element";
    const double = e.detail === 2;
    send({
      event_type: double ? "page_double_click" : "page_click",
      activity: `${double ? "Double-click" : "Click"} ${activityLabel(kind, info)} on ${host}`,
      click_count: e.detail,
      button: ["left", "middle", "right"][e.button] || "left",
      mouse_x: e.screenX, mouse_y: e.screenY,
      ...info,
    });
    if (el) watchControl(el, info, kind, e.clientX, e.clientY);
  }), true);

  document.addEventListener("contextmenu", safe((e) => {
    if (!e.isTrusted || !(e.target instanceof Element)) return;
    const el = e.target.closest(INTERACTIVE);
    const info = el ? describe(el) : contentInfo(e.target);
    const kind = el ? kindOf(info) : "element";
    send({ event_type: "page_click", activity: `Right-click ${activityLabel(kind, info)} on ${host}`,
           button: "right", ...info });
  }), true);

  // A field was edited and left: tells *which* field, never its content.
  document.addEventListener("change", safe((e) => {
    const el = e.target;
    if (!e.isTrusted || !(el instanceof Element)) return;
    const info = describe(el);
    const kind = kindOf(info);
    const extra = {};
    if (el.type === "checkbox" || el.type === "radio") extra.checked = el.checked;
    send({ event_type: "field_change", activity: `Fill ${activityLabel(kind, info)} on ${host}`, ...info, ...extra });
  }), true);

  document.addEventListener("submit", safe((e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement)) return;
    const name = clip(form.getAttribute("aria-label")) || form.getAttribute("name") || form.id || null;
    let action = null;
    try { action = new URL(form.action, location.href).pathname; } catch {}
    send({
      event_type: "form_submit",
      activity: `Submit form${labelName(name) ? ` '${labelName(name)}'` : ""} on ${host}`,
      element_name: name, element_type: "form", element_id: form.id || null,
      form_action: action, form_method: (form.method || "get").toLowerCase(),
      form_field_count: form.elements.length,
    });
  }), true);

  // ---- state changes ------------------------------------------------------
  // A clicked control that changes what it says ("Add to cart" -> "Remove",
  // "Follow" -> "Following") is a state change of the page.
  function watchControl(el, info, kind, x, y) {
    const before = info.element_name;
    const pressed = el.getAttribute("aria-pressed") ?? el.getAttribute("aria-checked") ?? el.getAttribute("aria-expanded");
    setTimeout(safe(() => {
      if (!el.isConnected) {
        // Frameworks (React, Vue) often swap the button for a new one ("Add to cart" ->
        // "Remove"): look at the control now under the same spot.
        const hit = document.elementFromPoint(x, y);
        const repl = hit && hit.closest(INTERACTIVE);
        if (!repl || repl.tagName !== el.tagName) return;
        el = repl;
      }
      const now = describe(el).element_name;
      const pressedNow = el.getAttribute("aria-pressed") ?? el.getAttribute("aria-checked") ?? el.getAttribute("aria-expanded");
      if (now && now !== before && labelName(now) && labelName(before)) {
        send({ event_type: "page_state_change", ...describe(el), state_before: before, state_after: now,
               activity: `${kind[0].toUpperCase() + kind.slice(1)} '${labelName(before)}' changed to '${labelName(now)}' on ${host}` });
      } else if (pressedNow !== pressed && pressedNow != null) {
        send({ event_type: "page_state_change", ...describe(el), state_before: pressed, state_after: pressedNow,
               activity: `${activityLabel(kind, info)} set to ${pressedNow} on ${host}` });
      }
    }), 600);
  }

  // Messages the page shows: errors, alerts, toasts, "Thank you for your order".
  // Only short texts (≤ 80 chars, numbers masked) are kept, so the label repeats across cases.
  const MSG = "[role=alert],[role=status],[aria-live=assertive],[aria-live=polite],.error,.alert,.toast,[data-test=error],.complete-header,h2.complete-header";
  const seenMsg = new WeakMap();
  function reportMessages(root) {
    if (!(root instanceof Element)) return;
    const nodes = root.matches(MSG) ? [root] : [...root.querySelectorAll(MSG)];
    for (const n of nodes) {
      const text = clip(n.innerText, 200);
      if (!text || text.length > 80 || seenMsg.get(n) === text) continue;
      seenMsg.set(n, text);
      const t = text.replace(/\d+/g, "#");
      send({ event_type: "page_message", activity: `Message '${t}' on ${host}`,
             element_name: t, element_type: n.getAttribute("role") || "message", element_selector: cssPath(n) });
    }
  }
  const startObserver = () => {
    if (!document.body) return;
    new MutationObserver(safe((muts) => {
      for (const m of muts) {
        if (m.type === "childList") m.addedNodes.forEach((n) => reportMessages(n));
        else reportMessages(m.target.parentElement && m.target.parentElement.closest ? m.target.parentElement.closest(MSG) : null);
      }
    })).observe(document.body, { childList: true, subtree: true, characterData: true });
  };
  if (document.body) startObserver(); else document.addEventListener("DOMContentLoaded", startObserver);
})();
