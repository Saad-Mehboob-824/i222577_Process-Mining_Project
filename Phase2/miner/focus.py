"""Zooming in on one process inside a mixed activity stream.

Nothing here knows about any particular website or app: everything is derived
from the URLs and window titles in the log.

1. enrich_browser_context: desktop events inside a browser (clicks, the file
   "Open" dialog, title changes) carry no URL. They get the URL of the page
   they belong to, so a URL filter keeps them.
2. url_template: /u/0/c/ODE5OTY4/a/ODky/details -> /u/{n}/c/{id}/a/{id}/details,
   so page *types* can be told apart and compared across cases.
3. url_id_keys: which URL segments are followed by an id (c/{id}, a/{id}...).
   Each one is a candidate "object" a case can be about.
4. focus_filter: keep events by site, URL pattern and window title, optionally
   with nearby events in other apps (e.g. picking the file in Explorer).
"""
import re
from collections import Counter
from urllib.parse import urlparse

import pandas as pd

# " - Google Chrome", " - Microsoft Edge", " — Mozilla Firefox"...
BROWSER_SUFFIX = re.compile(r"\s[-–—]\s(Google Chrome|Microsoft​? Edge|Mozilla Firefox|Brave|Opera)$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_TOKEN = re.compile(r"^[A-Za-z0-9_\-=]{8,}$")


# ---- 1. browser context for desktop events ------------------------------------
def enrich_browser_context(df, dialog_window_sec=120):
    """Fill url/domain on desktop events that happen inside a browser window.

    Matching, in order:
      a) the window title equals a page title the extension saw (most recent such
         page wins): "Assignment 2 - Classroom - Google Chrome" -> that page;
      b) windows that are not a page (file dialogs such as "Open", untitled
         popups) take the browser page that was active just before, within
         `dialog_window_sec` seconds.
    Pages of a browser profile without the extension stay without URL.
    Adds `url_inferred` = True on filled rows.
    """
    if "url" not in df or df["source"].ne("browser").all():
        return df
    df = df.copy()
    df["url_inferred"] = False
    browser_apps = set(df.loc[df["source"] == "browser", "app"].dropna())
    pages = df[(df["source"] == "browser") & df["url"].notna()
               & df["url"].astype(str).str.match(r"^(https?|file):")]
    if pages.empty:
        return df
    pages = pages[["timestamp", "url", "window_title"]].sort_values("timestamp")

    need = (df["source"] == "desktop") & df["app"].isin(browser_apps) & df["url"].isna()
    if not need.any():
        return df
    target = df.loc[need, ["timestamp", "window_title"]].copy()
    title = target["window_title"].fillna("").astype(str)
    is_page = title.str.contains(BROWSER_SUFFIX)
    target["page_title"] = title.str.replace(BROWSER_SUFFIX, "", regex=True)

    # a) by page title
    titled = pages[pages["window_title"].notna()].rename(columns={"window_title": "page_title"})
    found = pd.Series(index=target.index, dtype=object)
    a = target[is_page].reset_index().sort_values("timestamp")
    if not a.empty and not titled.empty:
        m = pd.merge_asof(a, titled.sort_values("timestamp"), on="timestamp", by="page_title",
                          direction="backward")
        # The page title often arrives a moment after the window title changes.
        m2 = pd.merge_asof(a, titled.sort_values("timestamp"), on="timestamp", by="page_title",
                           direction="forward", tolerance=pd.Timedelta(seconds=5))
        m["url"] = m["url"].fillna(m2["url"])
        found.loc[m["index"]] = m["url"].values

    # b) dialogs and other non-page windows of the browser
    b = target[~is_page].reset_index().sort_values("timestamp")
    if not b.empty:
        m = pd.merge_asof(b, pages[["timestamp", "url"]], on="timestamp", direction="backward",
                          tolerance=pd.Timedelta(seconds=dialog_window_sec))
        found.loc[m["index"]] = m["url"].values

    found = found.dropna()
    df.loc[found.index, "url"] = found
    df.loc[found.index, "url_inferred"] = True
    if "domain" not in df:
        df["domain"] = None
    df.loc[found.index, "domain"] = found.map(lambda u: urlparse(u).hostname)
    return df


# ---- 2. page types -------------------------------------------------------------
def _is_id(segment):
    if segment.isdigit():
        return True
    if _UUID.match(segment):
        return True
    # Opaque tokens: long, and mixing letters with digits or case (ODE5OTY4OTgyMzU5).
    return bool(_TOKEN.match(segment)) and (any(c.isdigit() for c in segment)
                                           or (segment != segment.lower() and segment != segment.upper()))


def url_template(url, keep_host=True):
    """Page type of a URL: ids replaced by {id}, numbers by {n}, query dropped."""
    if not isinstance(url, str) or not url:
        return None
    p = urlparse(url)
    if p.scheme not in ("http", "https", "file"):
        return None
    parts = []
    for seg in p.path.split("/"):
        if not seg:
            continue
        if seg.isdigit() and len(seg) <= 3:
            parts.append("{n}")
        elif _is_id(seg):
            parts.append("{id}")
        else:
            parts.append(seg)
    path = "/" + "/".join(parts)
    return f"{p.hostname}{path}" if keep_host else path


def url_table(df):
    """Page types in the log: template, events, distinct URLs, example."""
    if "url" not in df:
        return pd.DataFrame()
    d = df[df["url"].notna()].copy()
    d["page type"] = d["url"].map(url_template)
    d = d[d["page type"].notna()]
    if d.empty:
        return pd.DataFrame()
    out = d.groupby("page type").agg(events=("url", "size"), urls=("url", "nunique"),
                                     example=("url", "first"))
    return out.sort_values("events", ascending=False).reset_index()


# ---- 3. objects in URLs ---------------------------------------------------------
def url_id_keys(df, domain=None):
    """Segments followed by an id, e.g. {'classroom.google.com  /c/{id}': 120, '... /a/{id}': 40}.

    Returns a DataFrame: key (host + segment), regex, events, distinct ids, example.
    The regex captures the id, so it can be used directly as a case notion.
    """
    if "url" not in df:
        return pd.DataFrame()
    counts, ids, examples, depth = Counter(), {}, {}, {}
    for url in df["url"].dropna().astype(str):
        p = urlparse(url)
        if p.scheme not in ("http", "https") or (domain and p.hostname != domain):
            continue
        segs = [s for s in p.path.split("/") if s]
        for pos, (prev, seg) in enumerate(zip(segs, segs[1:])):
            small_number = seg.isdigit() and len(seg) <= 3  # /u/0, /page/2: not an object id
            if _is_id(seg) and not small_number and not prev.isdigit() and not _is_id(prev):
                key = (p.hostname, prev)
                counts[key] += 1
                ids.setdefault(key, set()).add(seg)
                examples.setdefault(key, url)
                depth[key] = max(depth.get(key, 0), pos)
    rows = [{
        "object": f"{host} · /{seg}/{{id}}",
        "regex": rf"{re.escape(host)}/(?:[^?#]*/)?{re.escape(seg)}/([^/?#\s|]+)",
        "events": n, "distinct ids": len(ids[(host, seg)]), "depth": depth[(host, seg)],
        "example": examples[(host, seg)],
    } for (host, seg), n in counts.items()]
    if not rows:
        return pd.DataFrame()
    # Most cases first; among equals, the deepest (most specific) object first:
    # /c/{id}/a/{id} -> the assignment before the course it belongs to.
    out = pd.DataFrame(rows).sort_values(["distinct ids", "depth", "events"], ascending=False)
    return out.drop(columns="depth").reset_index(drop=True)


# ---- 4. the focus filter ---------------------------------------------------------
PAGE_NOISE = {"page_title"}  # the extension's title-arrived event; the navigate event already covers it


def focus_filter(df, domains=None, url_regex=None, title_regex=None, context_sec=0, drop_page_noise=True):
    """Keep the events of one process.

    domains: keep events on these sites (desktop browser events included once
             enriched). url_regex / title_regex: further narrow down.
    context_sec: also keep events in *other* apps within this many seconds of a
             kept event (choosing a file in Explorer before uploading it).
    drop_page_noise: drop duplicate "page loaded" events, and desktop title
             changes of browser windows (the navigation is already logged).
    """
    if not (domains or url_regex or title_regex):
        out = df
    else:
        keep = pd.Series(True, index=df.index)
        if domains:
            keep &= df.get("domain", pd.Series(index=df.index, dtype=object)).isin(domains)
        if url_regex:
            keep &= df.get("url", pd.Series("", index=df.index)).fillna("").astype(str) \
                .str.contains(url_regex, regex=True, case=False)
        if title_regex:
            keep &= df["window_title"].fillna("").astype(str).str.contains(title_regex, regex=True, case=False)
        if context_sec:
            kept_times = df.loc[keep, "timestamp"].sort_values()
            if not kept_times.empty:
                kept_apps = set(df.loc[keep, "app"].dropna())
                t = df["timestamp"]
                idx = kept_times.searchsorted(t)
                before = kept_times.iloc[(idx - 1).clip(0)].values
                after = kept_times.iloc[idx.clip(max=len(kept_times) - 1)].values
                near = (abs(t.values - before) <= pd.Timedelta(seconds=context_sec)) | \
                       (abs(after - t.values) <= pd.Timedelta(seconds=context_sec))
                keep |= pd.Series(near, index=df.index) & ~df["app"].isin(kept_apps)
        out = df[keep]
    if drop_page_noise:
        browser_apps = set(out.loc[out["source"] == "browser", "app"].dropna())
        noise = out["event_type"].isin(PAGE_NOISE) | (
            (out["event_type"] == "title_change") & out["app"].isin(browser_apps))
        out = out[~noise]
    return out.copy()
