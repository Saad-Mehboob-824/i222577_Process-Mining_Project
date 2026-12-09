"""Process isolation: turn a raw desktop/browser activity stream into cases.

A raw activity log has no case id: it is one long stream of everything the user
did. Isolation decides (1) which events belong to the process of interest,
(2) which events belong to the same case, and (3) how fine-grained the
activity labels are.
"""
import re

import pandas as pd

CASE = "case_id"
ACT = "act"  # activity label used for mining (derived from `activity`)

# Logger bookkeeping, not user behaviour.
NOISE_TYPES = {
    "logger_start", "logger_stop", "logger_pause", "logger_resume", "logger_error",
    "window_present", "heartbeat", "idle_start", "idle_end",
}

CASE_NOTIONS = {
    "title_pattern": "Case id from window title / URL (regex)",
    "url_id": "One object in the URLs (e.g. each assignment, ticket, order)",
    "idle": "Work episode (split by idle time / gaps)",
    "session": "Logger session",
    "day": "Calendar day",
    "app_episode": "One application within a work episode",
    "tab": "Browser tab",
    "column": "Existing column (CSV/XES with case ids)",
}

LABELS = {
    "activity": "Full activity (e.g. Click button 'Save' in notepad)",
    "activity_title": "Activity + window title (e.g. Switch to wordpad [policy.rtf])",
    "activity_page": "Activity + page type for web events (e.g. … [/c/{id}/a/{id}/details])",
    "type_app": "Event type + app (e.g. click @ notepad)",
    "app": "Application only (app-switching process)",
}


# ---- 1. which events --------------------------------------------------------
def filter_events(df, event_types=None, apps=None, sources=None, drop_noise=True,
                  drop_generic_clicks=False):
    out = df
    if drop_noise and "event_type" in out:
        out = out[~out["event_type"].isin(NOISE_TYPES)]
    if event_types:
        out = out[out["event_type"].isin(event_types)]
    if apps:
        out = out[out["app"].isin(apps)]
    if sources:
        out = out[out["source"].isin(sources)]
    if drop_generic_clicks:
        # "Click text in x", "Click pane in x": clicks on content, not on a control.
        generic = out["activity"].str.match(r"^(Click|Double-click|Right-click) [a-z]+ (in|on) ")
        out = out[~generic]
    return out.copy()


# ---- 2. which case ----------------------------------------------------------
def _episodes(df, gap_min):
    """Number consecutive events into episodes: new episode after a gap,
    an idle period, or a logger restart."""
    gap = pd.Timedelta(minutes=gap_min)
    ts = df["timestamp"]
    new = ts.diff() > gap
    if "session_id" in df:
        new |= df["session_id"].ne(df["session_id"].shift())
    return new.cumsum()


def assign_cases(df, notion, gap_min=5.0, pattern=None, carry=True, column=None):
    """Return a copy of df with a case_id column; events without a case are dropped."""
    df = df.sort_values("timestamp", kind="stable").copy()
    if df.empty:
        df[CASE] = []
        return df

    if notion == "session":
        df[CASE] = df["session_id"].fillna("no-session").astype(str)
    elif notion == "day":
        df[CASE] = df["timestamp"].dt.tz_convert(None).dt.strftime("%Y-%m-%d")
    elif notion == "idle":
        df[CASE] = "episode-" + _episodes(df, gap_min).astype(str).str.zfill(4)
    elif notion == "app_episode":
        ep = _episodes(df, gap_min).astype(str).str.zfill(4)
        df = df[df["app"].notna()].copy()
        df[CASE] = "episode-" + ep.loc[df.index] + ":" + df["app"].astype(str)
    elif notion == "tab":
        if "tab_id" not in df:
            df = df.iloc[0:0].copy()
            df[CASE] = []
        else:
            df = df[df["tab_id"].notna()].copy()
            sess = df["session_id"].fillna("").astype(str)
            df[CASE] = sess + ":tab-" + df["tab_id"].astype("Int64").astype(str)
    elif notion == "column":
        df = df[df[column].notna()].copy()
        df[CASE] = df[column].astype(str)
    elif notion == "title_pattern":
        df[CASE] = _cases_from_titles(df, pattern, gap_min, carry)
        df = df[df[CASE].notna()].copy()
    elif notion == "url_id":
        # Only the URL (and a clicked link's target) identifies the object; titles
        # and element names are not searched, so other ids cannot leak in.
        df[CASE] = _cases_from_titles(df, pattern, gap_min, carry, fields=("url", "element_href"))
        df = df[df[CASE].notna()].copy()
    else:
        raise ValueError(notion)
    return df


def _cases_from_titles(df, pattern, gap_min, carry, lookahead_sec=15,
                       fields=("window_title", "element_name", "url")):
    """Case id = first capture group of `pattern` in the given fields.

    Default fields: window title, the clicked element (double-clicking
    "claim_07.txt" in Explorer happens before any window shows that name) and
    the URL. Events with no id (Calculator, a dialog, a click in another
    window) inherit the case of the last identified event, as long as it was
    less than `gap_min` minutes ago. This "carry forward" is what attaches the
    supporting steps of a task to the object the task is about.
    """
    rx = re.compile(pattern, re.IGNORECASE)
    gap = pd.Timedelta(minutes=gap_min)
    text = pd.Series("", index=df.index)
    for col in fields:
        if col in df:
            text = text + " | " + df[col].fillna("").astype(str)
    found = list(text.map(lambda s: (m.group(1) if m.groups() else m.group(0)) if (m := rx.search(s)) else None))
    times = list(df["timestamp"])

    # For each event, the next identified case and when it appears.
    nxt = [None] * len(found)
    upcoming = None
    for i in range(len(found) - 1, -1, -1):
        if found[i] is not None:
            upcoming = (found[i], times[i])
        nxt[i] = upcoming

    lookahead = pd.Timedelta(seconds=lookahead_sec)
    cases, current, last_ts = [], None, None
    for i, (ts, cid) in enumerate(zip(times, found)):
        if cid is not None:
            current, last_ts = cid, ts
            cases.append(cid)
        elif not carry:
            cases.append(None)
        # Lead-in steps (opening the folder, then double-clicking the file)
        # belong to the case that starts right after them.
        elif nxt[i] and nxt[i][0] != current and nxt[i][1] - ts <= lookahead:
            cases.append(nxt[i][0])
        elif current is not None and ts - last_ts <= gap:
            cases.append(current)
        else:
            cases.append(None)
    return pd.Series(cases, index=df.index, dtype=object)


# ---- 3. how fine-grained ----------------------------------------------------
def label_activities(df, mode="activity", merge_repeats=True, renames=None):
    """Set the `act` column used for mining.

    merge_repeats: collapse the same label repeated back-to-back within a case
    (five clicks on "Next" become one "Next" step).
    renames: list of (regex, replacement) applied to the label, for manual
    abstraction such as r"Click button '(OK|Yes)'.*" -> "Confirm".
    """
    df = df.copy()
    if mode == "activity":
        lab = df["activity"].astype(str)
    elif mode == "activity_title":
        # The window says *which* document: "Switch to wordpad" for policy.rtf and
        # for template.rtf are different steps. Numbers are masked so
        # decision_07.rtf and decision_12.rtf stay the same step.
        title = (df["window_title"].fillna("").astype(str)
                 .str.replace(r"\s+[-–—]\s+[^-–—]+$", "", regex=True)   # drop " - WordPad" suffix
                 .str.replace(r"\d+", "#", regex=True)
                 .str.slice(0, 40))
        lab = df["activity"].astype(str) + title.map(lambda t: f" [{t}]" if t else "")
    elif mode == "activity_page":
        # Web events say *which kind of page*: "Navigate within classroom.google.com"
        # becomes "... [/u/{n}/c/{id}/a/{id}/details]". Ids are masked, so the same
        # page type in different cases gets the same label.
        from .focus import BROWSER_SUFFIX, url_template
        page = df["url"].map(lambda u: url_template(u, keep_host=False)) if "url" in df else None
        lab = df["activity"].astype(str)
        if page is not None:
            suffix = page.map(lambda p: f" [{p}]" if isinstance(p, str) else "")
            # A file picker or other dialog opened from the page: name the dialog,
            # not the page behind it ("Click button 'Open' in chrome [Open dialog]").
            if "url_inferred" in df:
                title = df["window_title"].fillna("").astype(str)
                dialog = df["url_inferred"].fillna(False).astype(bool) & ~title.str.contains(BROWSER_SUFFIX)
                suffix = suffix.where(~dialog, " [" + title.str.replace(r"\d+", "#", regex=True) + " dialog]")
            lab = lab + suffix
    elif mode == "type_app":
        lab = df["event_type"].fillna("event").astype(str) + " @ " + \
            df["app"].fillna("").astype(str).str.replace(r"\.exe$", "", regex=True)
    elif mode == "app":
        lab = df["app"].fillna("unknown").astype(str).str.replace(r"\.exe$", "", regex=True)
    else:
        raise ValueError(mode)
    for rx, rep in renames or []:
        if rx:
            lab = lab.str.replace(rx, rep, regex=True)
    df[ACT] = lab
    df = df.sort_values([CASE, "timestamp"], kind="stable")
    if merge_repeats:
        same = (df[ACT] == df[ACT].shift()) & (df[CASE] == df[CASE].shift())
        df = df[~same]
    return df.reset_index(drop=True)


# ---- 4. reduce complexity ---------------------------------------------------
def filter_cases(df, min_events=1, max_events=None):
    size = df.groupby(CASE)[ACT].transform("size")
    keep = size >= min_events
    if max_events:
        keep &= size <= max_events
    return df[keep]


def top_activities(df, k):
    """Keep only the k most frequent activities (others removed from traces)."""
    if not k:
        return df
    top = df[ACT].value_counts().index[:k]
    return df[df[ACT].isin(top)]


def variants(df):
    """DataFrame of variants: sequence, number of cases, share, example case."""
    seqs = df.sort_values("timestamp", kind="stable").groupby(CASE)[ACT].agg(tuple)
    counts = seqs.value_counts()
    out = pd.DataFrame({
        "variant": [" → ".join(v) for v in counts.index],
        "cases": counts.values,
        "events": [len(v) for v in counts.index],
    })
    out["share %"] = (100 * out["cases"] / out["cases"].sum()).round(1)
    out.insert(0, "#", range(1, len(out) + 1))
    return out, seqs


def top_variants(df, k=None, coverage=None):
    """Keep cases of the k most frequent variants, or the most frequent variants
    that together cover `coverage` % of cases."""
    if not k and not coverage:
        return df
    _, seqs = variants(df)
    counts = seqs.value_counts()
    if coverage:
        cum = counts.cumsum() / counts.sum() * 100
        keep_variants = set(cum.index[: int((cum < coverage).sum()) + 1])
    else:
        keep_variants = set(counts.index[:k])
    keep_cases = seqs[seqs.isin(keep_variants)].index
    return df[df[CASE].isin(keep_cases)]


def to_pm4py(df):
    """Rename to pm4py's standard columns."""
    out = df[[CASE, ACT, "timestamp"]].rename(columns={
        CASE: "case:concept:name", ACT: "concept:name", "timestamp": "time:timestamp"})
    return out.reset_index(drop=True)
