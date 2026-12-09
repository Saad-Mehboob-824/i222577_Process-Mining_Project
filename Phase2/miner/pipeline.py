"""The Phase 2 v1 flow: application -> (website) -> cases -> model -> conformance.

Everything is derived from the log itself: the list of applications, the
websites seen inside a browser, the objects in the URLs and the window titles.
Nothing is specific to one app or site.
"""
import collections
import re
from collections import Counter

import pandas as pd

from . import focus, isolation, loading
from .isolation import ACT, CASE

FRIENDLY = {
    "chrome.exe": "Google Chrome", "msedge.exe": "Microsoft Edge", "firefox.exe": "Firefox",
    "explorer.exe": "File Explorer", "notepad.exe": "Notepad", "claude.exe": "Claude",
    "code.exe": "VS Code", "cmd.exe": "Command Prompt", "calculatorapp.exe": "Calculator",
    "wordpad.exe": "WordPad", "winword.exe": "Word", "excel.exe": "Excel",
    "powerpnt.exe": "PowerPoint", "mstsc.exe": "Remote Desktop", "brave.exe": "Brave",
    "opera.exe": "Opera", "windowsterminal.exe": "Terminal", "teams.exe": "Teams",
}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"}
SYSTEM = {"shellexperiencehost.exe", "lockapp.exe", "wgc.exe", "searchapp.exe", "consent.exe",
          "applicationframehost.exe", "screenclippinghost.exe", "credentialuibroker.exe",
          "helppane.exe", "wixstdba.exe"}
ALL = "*"
# "Inbox - Gmail - Google Chrome" -> page title "Inbox - Gmail"
APP_SUFFIX = re.compile(r"\s[-–—|]\s[^-–—|]+$")


def friendly(app):
    if not isinstance(app, str):
        return "unknown"
    return FRIENDLY.get(app.lower(), re.sub(r"\.exe$", "", app, flags=re.I).capitalize())


# ---- loading ---------------------------------------------------------------------
def sources():
    days = [{"id": p.name, "label": p.stem.replace("events_", ""), "kb": p.stat().st_size // 1024}
            for p in loading.list_phase1_logs()]
    return {"days": days, "demo": DEMO.exists()}


DEMO = loading.Path(__file__).resolve().parents[1] / "sample_data" / "demo_expense_claims.jsonl"


def load(ids):
    files = []
    for i in ids:
        if i == "demo":
            files.append((DEMO.name, DEMO.read_bytes()))
        else:
            p = loading.PHASE1_LOGS / i
            if p.parent != loading.PHASE1_LOGS or not p.exists():
                raise ValueError(f"no such log: {i}")
            files.append((p.name, p.read_bytes()))
    df = loading.load_files(files)
    if df.empty:
        raise ValueError("The selected logs are empty.")
    for col in ("url", "domain", "tab_id", "element_href"):
        if col not in df:
            df[col] = None
    df = focus.enrich_browser_context(df)
    if "url_inferred" not in df:
        df["url_inferred"] = False
    df = isolation.filter_events(df, drop_noise=True)
    return df


# ---- step 1: applications ----------------------------------------------------------
def apps(df):
    rows = []
    for app, g in df[df["app"].notna()].groupby("app"):
        if app.lower() in SYSTEM:
            continue
        is_browser = app.lower() in BROWSERS or g["source"].eq("browser").any()
        rows.append({
            "app": app, "name": friendly(app), "events": int(len(g)), "browser": bool(is_browser),
            "sites": int(len(sites(df, app))) if is_browser else 0,
            "titles": int(g["window_title"].nunique()),
        })
    rows.sort(key=lambda r: -r["events"])
    return rows


# ---- step 2: websites inside a browser ---------------------------------------------
def _page_site(title):
    """Site name from a page title when the browser has no extension:
    'Inbox (3) - Gmail - Mozilla Firefox' -> 'Gmail'."""
    title = str(title or "")
    if not focus.BROWSER_SUFFIX.search(title):
        return None  # not a page window (dialog, popup)
    t = focus.BROWSER_SUFFIX.sub("", title)
    parts = re.split(r"\s[-–—|]\s", t)
    return parts[-1].strip() if parts and parts[-1].strip() else None


def sites(df, app):
    ev = df[df["app"] == app]
    out = []
    dom = ev["domain"].dropna().astype(str)
    dom = dom[dom.str.contains(r"\.", regex=True) & ~dom.str.contains("%")]
    for d, n in dom.value_counts().items():
        sub = ev[ev["domain"] == d]
        out.append({"id": d, "label": d, "events": int(n), "how": "url",
                    "pages": int(sub["url"].map(focus.url_template).nunique()),
                    "inferred": int(sub["url_inferred"].fillna(False).astype(bool).sum())})
    if not out:  # no extension in this browser: fall back to page titles
        names = ev["window_title"].map(_page_site).dropna()
        for s, n in names.value_counts().items():
            if n >= 2:
                out.append({"id": "title:" + s, "label": s, "events": int(n), "how": "title",
                            "pages": int(ev.loc[names[names == s].index, "window_title"].nunique()),
                            "inferred": 0})
    return out


# ---- step 3: scope, case notions, cases --------------------------------------------
TAB_EVENTS = {"tab_open", "tab_activate", "tab_close"}


def scope(df, app, site=None, context_sec=0, drop_generic=True, in_page_only=True):
    if app == ALL:
        ev = df[~df["app"].fillna("").str.lower().isin(SYSTEM)]
    else:
        ev = df[df["app"] == app]
    if site:
        if site.startswith("title:"):
            names = ev["window_title"].map(_page_site)
            ev = ev[names == site[6:]]
        else:
            ev = ev[ev["domain"] == site]
            if in_page_only and ev["event_type"].astype(str).str.startswith("page_").any():
                # The extension sees the page itself (clicks, fields, messages): the
                # browser-window events add only noise (tab switches, the Reload button,
                # a second copy of each click). Dialogs the page opened (file "Open") stay.
                title = ev["window_title"].fillna("").astype(str)
                dialog = ev["url_inferred"].fillna(False).astype(bool) & ~title.str.contains(focus.BROWSER_SUFFIX)
                ev = ev[((ev["source"] == "browser") & ~ev["event_type"].isin(TAB_EVENTS)) | dialog]
            # Every page change names its page type (older logs said "Navigate within site").
            nav = ev["event_type"] == "navigate"
            page = ev.loc[nav, "url"].map(lambda u: focus.url_template(u, keep_host=False))
            ev = ev.copy()
            ev.loc[nav & page.reindex(ev.index).notna(), "activity"] = "Navigate to " + page.dropna()
            # The site is known: "Click button 'Checkout' on www.x.com" -> "Click button 'Checkout'"
            ev = ev.assign(activity=ev["activity"].str.replace(f" (on|within) {re.escape(site)}$", "", regex=True)
                           .str.replace(f"^Navigate to {re.escape(site)}$", "Navigate to site", regex=True))
    if context_sec and app != ALL and not ev.empty:
        # also the steps done in other apps right around it (picking a file in Explorer)
        t = ev["timestamp"].sort_values()
        others = df[(df["app"] != app) & ~df["app"].fillna("").str.lower().isin(SYSTEM)]
        idx = t.searchsorted(others["timestamp"])
        before = t.iloc[(idx - 1).clip(0)].values
        after = t.iloc[idx.clip(max=len(t) - 1)].values
        tol = pd.Timedelta(seconds=context_sec)
        near = (abs(others["timestamp"].values - before) <= tol) | (abs(after - others["timestamp"].values) <= tol)
        ev = pd.concat([ev, others[near]]).sort_values("timestamp", kind="stable")
    browser = set(df.loc[df["source"] == "browser", "app"].dropna()) | {a for a in df["app"].dropna() if a.lower() in BROWSERS}
    noise = ev["event_type"].isin(focus.PAGE_NOISE) | ((ev["event_type"] == "title_change") & ev["app"].isin(browser))
    ev = ev[~noise]
    if drop_generic:
        ev = ev[~ev["activity"].str.match(r"^(Click|Double-click|Right-click) [a-z]+ (in|on) ")]
    return ev.copy()


def _guess_regex(ev):
    """A recurring 'word_07' / 'word-12' / 'word 3' token in titles and clicked names."""
    text = pd.concat([ev["window_title"], ev.get("element_name", pd.Series(dtype=object))]).dropna().astype(str)
    c = Counter()
    for t in text:
        for m in re.finditer(r"\b([A-Za-z]{3,})[_\- #]?(\d{1,6})\b", t):
            c[m.group(1).lower()] += 1
    for word, n in c.most_common(5):
        rx = rf"{word}[_\- #]?(\d+)"
        ids = text.str.extract("(?i)" + rx)[0].dropna().unique()
        if len(ids) >= 2:
            return rx
    return ""


def notions(ev, app, site):
    out = []
    if site and not site.startswith("title:"):
        keys = focus.url_id_keys(ev, domain=site)
        if not keys.empty:
            keys = keys.copy()
            keys["depth"] = keys["regex"].str.len()
            for _, k in keys.iterrows():
                seg = k["object"].split("·")[-1].strip()
                out.append({"id": "url:" + k["regex"], "label": f"Each {seg} in the URL",
                            "hint": f"{k['distinct ids']} distinct · e.g. {k['example'][:70]}",
                            "cases": int(k["distinct ids"])})
        out.extend(_round_notions(ev))
        out.append({"id": "visit", "label": "Each visit (split by gaps)", "hint": "a new case after a pause", "cases": None})
        out.append({"id": "tab", "label": "Each browser tab", "hint": "one case per tab", "cases": None})
    else:
        out.append({"id": "doc", "label": "Each document / window title", "hint": "notes.txt, Downloads, a chat…", "cases": None})
        out.append({"id": "visit", "label": "Each usage session (split by gaps)", "hint": "a new case after a pause", "cases": None})
        rx = _guess_regex(ev)
        out.append({"id": "regex", "label": "Id in title (regex)", "hint": rx or "type a regex with one (group)",
                    "cases": None, "regex": rx})
    out.append({"id": "day", "label": "Each day", "hint": "daily routine", "cases": None})
    return out


def _pages(ev):
    return ev["url"].map(lambda u: focus.url_template(u, keep_host=False))


def _arrivals(ev):
    """Page type of every navigation event, in time order."""
    nav = ev[ev["event_type"] == "navigate"].sort_values("timestamp", kind="stable")
    return _pages(nav).dropna()


def _round_notions(ev):
    """Sites without ids in the URL (shops, forms): a case is one *round* through
    the pages, e.g. browse -> cart -> checkout -> complete. Offered: a case ends
    on a page (the last step of a funnel), or starts on a page."""
    arr = _arrivals(ev)
    counts = arr.value_counts()
    pages = [p for p, n in counts.items() if n >= 2]
    if not pages:
        return []
    # Depth of each page: how many page changes after the most visited page (the hub).
    hub = counts.index[0]
    depth, since = Counter(), None
    for p in arr:
        since = 0 if p == hub else (since + 1 if since is not None else None)
        if since:
            depth[p] += since
    mean_depth = {p: depth[p] / counts[p] for p in pages}
    # Only pages visited often enough to mark a round (≥ ¼ of the hub's visits) can end one by default.
    common = {p for p in pages if counts[p] >= max(3, counts[hub] / 4)}
    ordered = sorted(pages, key=lambda p: (p not in common, -mean_depth.get(p, 0)))
    out = []
    for p in ordered[:6]:
        out.append({"id": "end:" + p, "label": f"Each round ending at {p}", "cases": int(counts[p]),
                    "hint": f"a case closes after {p} ({counts[p]} arrivals); the next starts with the next page",
                    "depth": round(mean_depth.get(p, 0), 2) if p in common else 0})
    for p in sorted(pages, key=lambda p: -counts[p])[:3]:
        out.append({"id": "start:" + p, "label": f"Each round starting at {p}", "cases": int(counts[p]),
                    "hint": f"a new case every time you arrive at {p}"})
    return out


def default_notion(opts, app, site):
    url = [o for o in opts if o["id"].startswith("url:") and o["cases"] >= 2]
    if url:
        return max(url, key=lambda o: len(o["id"]))["id"]  # the most specific object (/a/{id} over /c/{id})
    url = [o for o in opts if o["id"].startswith("url:")]
    if url:
        return max(url, key=lambda o: len(o["id"]))["id"]
    ends = [o for o in opts if o["id"].startswith("end:") and o.get("depth", 0) >= 2]
    if ends:
        return ends[0]["id"]  # the deepest page of the funnel (checkout complete, order sent)
    rx = [o for o in opts if o["id"] == "regex" and o.get("regex")]
    if app == ALL and rx:
        return "regex"
    return "visit"


def _doc_cases(ev, gap_min):
    title = ev["window_title"].fillna("").astype(str)
    title = title.str.replace(focus.BROWSER_SUFFIX, "", regex=True)
    title = title.str.replace(APP_SUFFIX, "", regex=True).str.lstrip("*● ").str.strip()
    title = title.where(title != "")
    # events with no title (a key press) belong to the window that was in front
    title = title.ffill(limit=50)
    return title


def _round_cases(ev, page, at_end, gap_min):
    """Split the stream into rounds at arrivals on `page` (and at long pauses)."""
    ev = ev.sort_values("timestamp", kind="stable").copy()
    nav_page = _pages(ev).where(ev["event_type"] == "navigate")
    gap = ev["timestamp"].diff() > pd.Timedelta(minutes=gap_min)
    if at_end:
        # a new round starts at the first page change *after* being on the end page
        on_end = nav_page.ffill() == page
        new = (ev["event_type"] == "navigate") & (nav_page != page) & on_end.shift(fill_value=False)
    else:
        new = nav_page == page
    rid = (new | gap).cumsum()
    ev[CASE] = "round-" + rid.astype(str).str.zfill(3)
    return ev


def make_cases(ev, notion, gap_min=10.0, regex=None):
    if notion.startswith("end:"):
        return _round_cases(ev, notion[4:], True, gap_min)
    if notion.startswith("start:"):
        return _round_cases(ev, notion[6:], False, gap_min)
    if notion.startswith("url:"):
        return isolation.assign_cases(ev, "url_id", gap_min=gap_min, pattern=notion[4:], carry=True)
    if notion == "visit":
        return isolation.assign_cases(ev, "idle", gap_min=gap_min)
    if notion == "tab":
        return isolation.assign_cases(ev, "tab")
    if notion == "day":
        return isolation.assign_cases(ev, "day")
    if notion == "doc":
        ev = ev.sort_values("timestamp", kind="stable").copy()
        ev[CASE] = _doc_cases(ev, gap_min)
        return ev[ev[CASE].notna()].copy()
    if notion == "regex":
        if not regex:
            raise ValueError("Type a regex with one (group) that captures the id.")
        re.compile(regex)
        return isolation.assign_cases(ev, "title_pattern", gap_min=gap_min, pattern=regex, carry=True)
    raise ValueError(notion)


LABEL_MODES = {
    "high": "HIGH LEVEL · one step per page / window visit",
    "activity_page": "Step + page type",
    "type_page": "Event type + page type (coarse)",
    "activity": "Step",
    "activity_title": "Step + window title",
    "type_app": "Event type + app (coarse)",
}


_LOGIN = re.compile(r"(log ?in|sign ?in|password)", re.I)
_LOGOUT = re.compile(r"(log ?out|sign ?out)", re.I)
_FORM = re.compile(r"^Submit form '([^']+)'")


def _page_name(page):
    """'/checkout-step-one.html' -> 'Checkout step one', '/' -> 'Home',
    '/u/{n}/c/{id}' -> '/u/{n}/c/{id}' (cryptic one-letter segments: keep the URL pattern)."""
    segs = [x for x in str(page).strip("/").split("/") if x and not x.startswith("{")]
    if not segs:
        return "Home"
    if max(len(x) for x in segs) <= 3:
        return str(page)
    segs = [re.sub(r"\.(html?|php|aspx?)$", "", x).replace("-", " ").replace("_", " ") for x in segs[-3:]]
    name = " › ".join(segs).strip()
    return name[:1].upper() + name[1:] if name else "Home"


def _window_name(title, app):
    """Window title without numbers and the app suffix: one label per kind of window."""
    t = re.sub(r"\s[-–—|]\s[^-–—|]*$", "", str(title or "")).strip() or friendly(app)
    t = re.sub(r"\d+", "#", t)
    return f"{friendly(app)}: {t[:40]}"


def _page_titles(low, key):
    """A readable name per page from its tab title, when the title is steady
    (same on most visits) and distinctive (no other page has it). The site's
    brand ('... - Google Classroom', 'Swag Labs' on every page) is dropped first.
    Titles that change per visit (a course or document name) are not used."""
    if "window_title" not in low:
        return {}
    t = low["window_title"].fillna("").astype(str).str.replace(focus.BROWSER_SUFFIX, "", regex=True).str.strip()
    parts = t.str.rsplit(r" - ", n=1)
    last = parts.str[-1]
    brand = last[t != ""].value_counts()
    if len(brand) and brand.iloc[0] > 0.5 * (t != "").sum():
        b = brand.index[0]
        t = t.where(last != b, parts.str[0].where(parts.str.len() > 1, ""))
    t = t.str.replace(r"\(\d+\)\s*", "", regex=True).str.strip()
    best = {}
    for page, idx in key.groupby(key).groups.items():
        vc = t.loc[idx][t.loc[idx] != ""].value_counts()
        if len(vc) and vc.iloc[0] >= 0.6 * vc.sum() and 2 < len(vc.index[0]) <= 40:
            best[page] = vc.index[0]
    dup = collections.Counter(best.values())
    return {pg: n for pg, n in best.items() if dup[n] == 1}


def _page_names(low, key):
    """One name per page for the whole log (never per visit, or the same page
    would become two activities): the form most often submitted on that page
    ('Login', 'Checkout information'); 'Login' if the page has a login or
    password control; otherwise the page's own path name. Two pages never
    share a name."""
    acts = low["activity"].astype(str)
    titles = _page_titles(low, key)
    names = {}
    for page, idx in key.groupby(key).groups.items():
        a = acts.loc[idx]
        forms = a.str.extract(_FORM)[0].dropna().str.strip()
        if len(forms):
            name = forms.value_counts().index[0].capitalize()
        elif a.str.contains(_LOGIN).any():
            name = "Login"
        else:
            name = titles.get(page) or _page_name(page)
        if _LOGIN.search(name):
            name = "Login"
        names[page] = name
    taken = collections.Counter(names.values())
    return {pg: (n if taken[n] == 1 else f"{n} ({_page_name(pg)})") for pg, n in names.items()}


def _high_level(cases):
    """Event abstraction: low-level clicks/typing become business steps.
    Websites: each visit to a page (all clicks, typing and the navigation that
    opened it) is one step, named once per page (see _page_names).
    Desktop apps: each stay in one kind of window is one step."""
    low = isolation.label_activities(cases, mode="activity_page", merge_repeats=False)
    nav = low["activity"].astype(str).str.extract(r"^Navigate to (/\S*)")[0]
    page = low[ACT].astype(str).str.extract(r"\[([^\]]*)\]$")[0]
    page = nav.fillna(page)
    web = page.notna().any()
    if web:
        key = page.ffill().bfill().fillna("?")
        names = _page_names(low, key)
    else:
        key = pd.Series([_window_name(t, a) for t, a in zip(low["window_title"], low["app"])], index=low.index)
        names = {k: k for k in key.unique()}
    new = (key != key.shift()) | (low[CASE] != low[CASE].shift())
    low["_grp"] = new.cumsum()
    rows = []
    for _, g in low.groupby("_grp", sort=False):
        first = g.iloc[0].copy()
        first[ACT] = names[key.loc[g.index[0]]]
        first["low_level_steps"] = len(g)
        first["low_level"] = " → ".join(dict.fromkeys(g["activity"].astype(str).tolist()))[:400]
        rows.append(first)
    return pd.DataFrame(rows).drop(columns=["_grp"], errors="ignore")


def labels(cases, mode, merge=True):
    if mode == "high":
        out = _high_level(cases)
        if merge:
            same = (out[ACT] == out[ACT].shift()) & (out[CASE] == out[CASE].shift())
            out = out[~same]
        return out.reset_index(drop=True)
    if mode == "type_page":
        # "click [/c/{id}/a/{id}/details]": what kind of thing happened on which page type
        out = isolation.label_activities(cases, mode="activity_page", merge_repeats=False)
        page = out[ACT].str.extract(r"(\[[^\]]*\])$")[0].fillna("")
        out[ACT] = out["event_type"].fillna("event").astype(str).str.replace("page_", "", regex=False) + " " + page
        out[ACT] = out[ACT].str.strip()
        if merge:
            same = (out[ACT] == out[ACT].shift()) & (out[CASE] == out[CASE].shift())
            out = out[~same]
        return out.reset_index(drop=True)
    out = isolation.label_activities(cases, mode=mode, merge_repeats=False)
    # "Navigate to /cart.html" already names its page: no " [/cart.html]" suffix.
    nav = out["activity"].str.startswith("Navigate to /")
    out.loc[nav, ACT] = out.loc[nav, "activity"]
    if merge:
        same = (out[ACT] == out[ACT].shift()) & (out[CASE] == out[CASE].shift())
        out = out[~same]
    return out.reset_index(drop=True)


def build(df, p):
    """All of step 3 from request parameters p. Returns (log, info dict)."""
    app, site = p.get("app"), p.get("site") or None
    ev = scope(df, app, site, context_sec=float(p.get("context_sec") or 0),
               drop_generic=bool(p.get("drop_generic", True)), in_page_only=bool(p.get("in_page_only", True)))
    opts = notions(ev, app, site)
    notion = p.get("notion") or default_notion(opts, app, site)
    if notion not in {o["id"] for o in opts}:
        notion = default_notion(opts, app, site)
    regex = p.get("regex")
    if notion == "regex" and not regex:
        regex = next((o.get("regex") for o in opts if o["id"] == "regex"), "")
    web = bool(site and not site.startswith("title:"))
    mode = p.get("labels") or ("high" if web else "activity")
    gap = float(p.get("gap_min") or 10)
    cases = make_cases(ev, notion, gap, regex) if not ev.empty else ev.assign(**{CASE: []})
    log = labels(cases, mode, merge=bool(p.get("merge", True))) if not cases.empty else cases.assign(**{ACT: []})
    if not log.empty:
        log = isolation.filter_cases(log, min_events=int(p.get("min_events") or 2))
    info = {"scope_events": int(len(ev)), "notions": opts, "notion": notion, "regex": regex or "",
            "labels": mode, "label_modes": LABEL_MODES, "gap_min": gap}
    return log, info


def summary(log, info):
    if log.empty:
        return {**info, "cases": [], "variants": [], "stats": {"events": 0, "cases": 0, "variants": 0,
                                                               "activities": 0}, "verdict": verdict(0, 0, 0)}
    var, seqs = isolation.variants(log)
    vid = {tuple(v.split(" → ")): i for i, v in zip(var["#"], var["variant"])}
    g = log.groupby(CASE)
    cases = pd.DataFrame({
        "case": g.size().index.astype(str), "events": g.size().values,
        "start": g["timestamp"].min().values, "end": g["timestamp"].max().values,
    })
    # .values drops the time zone (UTC); keep local time for display
    cases["start"] = g["timestamp"].min().reset_index(drop=True)
    cases["end"] = g["timestamp"].max().reset_index(drop=True)
    cases["minutes"] = ((cases["end"] - cases["start"]).dt.total_seconds() / 60).round(1)
    var_of = {str(k): vid.get(v) for k, v in seqs.items()}
    cases["variant"] = cases["case"].map(var_of)
    cases = cases.sort_values("start")
    stats = {"events": int(len(log)), "cases": int(log[CASE].nunique()), "variants": int(len(var)),
             "activities": int(log[ACT].nunique()),
             "web steps inferred": int(log["url_inferred"].fillna(False).astype(bool).sum()) if "url_inferred" in log else 0}
    return {**info, "stats": stats, "verdict": verdict(stats["cases"], stats["variants"], stats["activities"]),
            "cases": records(cases.assign(start=cases["start"].astype(str).str.slice(5, 16),
                                          end=cases["end"].astype(str).str.slice(11, 19))),
            "variants": records(var.head(60))}


def verdict(cases, variants, activities):
    """Is this enough to mine? Plain-language feasibility check."""
    if cases == 0:
        return {"level": "no", "text": "No cases. Try another case notion or a lower minimum length."}
    if cases == 1:
        return {"level": "weak", "text": "1 case: you see the steps, but a model needs the task repeated. "
                                         "Do it 3–5 more times while the logger runs."}
    if cases < 5:
        return {"level": "weak", "text": f"{cases} cases: enough for a first model; 5+ makes conformance meaningful."}
    if activities > 60:
        return {"level": "ok", "text": f"{cases} cases but {activities} distinct steps: the model will be wide. "
                                       "Use coarser labels or keep the most frequent variants."}
    return {"level": "good", "text": f"{cases} cases, {variants} variants: ready for discovery and conformance."}


def case_events(log, case_id):
    ev = log[log[CASE].astype(str) == str(case_id)].sort_values("timestamp")
    cols = [c for c in ("timestamp", ACT, "low_level", "app", "event_type", "window_title", "url") if c in ev]
    out = ev[cols].copy()
    out["timestamp"] = out["timestamp"].astype(str).str.slice(11, 19)
    return records(out)


def dfg(log, min_edge=1):
    seqs = log.sort_values("timestamp", kind="stable").groupby(CASE)[ACT].agg(list)
    d, s, e = Counter(), Counter(), Counter()
    for seq in seqs:
        if not seq:
            continue
        s[seq[0]] += 1
        e[seq[-1]] += 1
        for a, b in zip(seq, seq[1:]):
            d[(a, b)] += 1
    from .viz import dfg_dot
    return dfg_dot(dict(d), dict(s), dict(e), min_edge=min_edge)


def records(df):
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            df[c] = df[c].astype(str)
    return [{k: (None if (isinstance(v, float) and pd.isna(v)) or v is pd.NaT else
                 (v.item() if hasattr(v, "item") else v)) for k, v in r.items()}
            for r in df.to_dict("records")]
