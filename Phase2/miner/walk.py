"""Step-by-step versions of the three conformance checks, for teaching/inspection.

- token_walk:   plays the token game for one trace on the Petri net and records
                every step (p, c, m, r counters and the marking after it).
- footprints:   log footprint matrix vs model footprint matrix, the cells that
                differ, and per-trace violations of the model's footprint.
- align_steps:  one optimal alignment (from pm4py) as a list of moves with costs.

Places and transitions get short stable names (P1.., T1..) that are also the
node ids in the drawn Petri net, so the UI can animate tokens on the drawing.
"""
from collections import Counter, deque

SEP = " → "
STD = 10000  # pm4py's cost of one log or model move (silent model moves cost 1)


# ---- names -------------------------------------------------------------------------
def canonical_order(net, im):
    """Places and transitions in an order that depends only on the net's structure.
    pm4py keeps them in sets ordered by memory address, so the same model would come out
    in a different order (and Graphviz would draw a different picture) on every Discover.
    Walk breadth-first from the initial marking; siblings are ordered by what they lead to."""
    def ahead(n, depth=3):
        # visible labels reachable within a few steps: tells silent nodes apart
        seen, front, out = {n}, [n], []
        for _ in range(depth):
            nxt = []
            for x in front:
                for a in x.out_arcs:
                    y = a.target
                    if y not in seen:
                        seen.add(y)
                        nxt.append(y)
                        if getattr(y, "label", None):
                            out.append(y.label)
            front = nxt
        return tuple(sorted(out))

    def key(n):
        return (getattr(n, "label", None) is None, str(getattr(n, "label", "") or ""), ahead(n), str(n.name))

    order, seen = [], set()
    queue = sorted(im, key=key)
    seen.update(queue)
    while queue:
        n = queue.pop(0)
        order.append(n)
        for y in sorted((a.target for a in n.out_arcs), key=key):
            if y not in seen:
                seen.add(y)
                queue.append(y)
    rest = [n for n in list(net.places) + list(net.transitions) if n not in seen]
    order += sorted(rest, key=key)
    places = set(net.places)
    return [n for n in order if n in places], [n for n in order if n not in places]


def node_names(net, im, fm):
    places, trans = canonical_order(net, im)
    names, i = {}, 0
    for p in places:
        if p in im:
            names[p] = "i"
        elif p in fm:
            names[p] = "o"
        else:
            i += 1
            names[p] = f"P{i}"
    k = j = 0
    for t in trans:
        if t.label is None:
            j += 1
            names[t] = f"τ{j}"
        else:
            k += 1
            names[t] = f"T{k}"
    return names


# ---- token game ----------------------------------------------------------------------
def _pre(t):
    return [(a.source, a.weight) for a in t.in_arcs]


def _post(t):
    return [(a.target, a.weight) for a in t.out_arcs]


def _enabled(t, m):
    return all(m[p] >= w for p, w in _pre(t))


def _fire(t, m):
    m = Counter(m)
    for p, w in _pre(t):
        m[p] -= w
    for p, w in _post(t):
        m[p] += w
    return +m


def _key(m):
    return frozenset((p, n) for p, n in m.items() if n)


def _silent_path(net, m, goal, max_states=3000):
    """Shortest sequence of silent transitions from marking m to a marking where goal(m) holds."""
    silent = [t for t in net.transitions if t.label is None]
    if goal(m):
        return []
    seen = {_key(m)}
    q = deque([(m, [])])
    while q and len(seen) < max_states:
        cur, path = q.popleft()
        if len(path) >= 12:
            continue
        for t in silent:
            if _enabled(t, cur):
                nxt = _fire(t, cur)
                k = _key(nxt)
                if k in seen:
                    continue
                if goal(nxt):
                    return path + [t]
                seen.add(k)
                q.append((nxt, path + [t]))
    return None


def token_walk(net, im, fm, trace, names):
    """Replay `trace` (tuple of labels) and record each step.

    Counters as in van der Aalst: p produced, c consumed, m missing, r remaining.
    fitness = ½(1 − m/c) + ½(1 − r/p).
    """
    by_label = {}
    for t in net.transitions:
        if t.label is not None:
            by_label.setdefault(t.label, []).append(t)
    mk = Counter(im)
    p = sum(im.values())
    c = miss = 0
    steps = []

    def snap(event, action, fired=(), missing_at=(), kind="ok"):
        steps.append({
            "event": event, "action": action, "kind": kind,
            "fired": [names[t] for t in fired], "missing_at": [names[x] for x in missing_at],
            "p": p, "c": c, "m": miss, "marking": {names[x]: n for x, n in mk.items() if n},
        })

    snap("start", f"Put {p} token(s) in the initial place i. p = {p}.")
    for a in trace:
        ts = by_label.get(a)
        if not ts:
            snap(a, "Not in the model at all: no transition to fire. The trace cannot fit.", kind="bad")
            continue
        t = next((t for t in ts if _enabled(t, mk)), None)
        if t is None:
            path = _silent_path(net, mk, lambda m: any(_enabled(x, m) for x in ts))
            if path:
                for s in path:
                    c += sum(w for _, w in _pre(s))
                    p += sum(w for _, w in _post(s))
                    mk = _fire(s, mk)
                snap(a, f"Not enabled yet: fire silent {', '.join(names[s] for s in path)} first "
                        f"(invisible routing steps, allowed for free).", fired=path, kind="silent")
                t = next(x for x in ts if _enabled(x, mk))
        if t is None:
            t = ts[0]
            lacking = [(pl, w - mk[pl]) for pl, w in _pre(t) if mk[pl] < w]
            for pl, n in lacking:
                mk[pl] += n
                miss += n
            cons = sum(w for _, w in _pre(t))
            prod = sum(w for _, w in _post(t))
            c += cons
            p += prod
            mk = _fire(t, mk)
            snap(a, f"{names[t]} is NOT enabled: add {sum(n for _, n in lacking)} missing token(s) in "
                    f"{', '.join(names[x] for x, _ in lacking)}, then fire it: consume {cons}, produce {prod}.",
                 fired=[t], missing_at=[x for x, _ in lacking], kind="bad")
            continue
        cons = sum(w for _, w in _pre(t))
        prod = sum(w for _, w in _post(t))
        c += cons
        p += prod
        mk = _fire(t, mk)
        snap(a, f"Fire {names[t]}: consume {cons}, produce {prod}.", fired=[t])

    # end of trace: route to the final marking with silent steps, then consume it
    path = _silent_path(net, mk, lambda m: all(m[x] >= n for x, n in fm.items()))
    if path:
        for s in path:
            c += sum(w for _, w in _pre(s))
            p += sum(w for _, w in _post(s))
            mk = _fire(s, mk)
        snap("end", f"Trace finished: fire silent {', '.join(names[s] for s in path)} to reach the end place.",
             fired=path, kind="silent")
    lacking = [(x, n - mk[x]) for x, n in fm.items() if mk[x] < n]
    for x, n in lacking:
        miss += n
        mk[x] += n
    c += sum(fm.values())
    for x, n in fm.items():
        mk[x] -= n
    mk = +mk
    r = sum(mk.values())
    msg = f"Consume the final token from o (c = {c})."
    if lacking:
        msg = f"The end place o is empty: {sum(n for _, n in lacking)} missing token. " + msg
    if r:
        msg += f" {r} token(s) left behind in {', '.join(sorted(names[x] for x in mk))}: these are remaining (r = {r})."
    snap("end", msg, missing_at=[x for x, _ in lacking], kind="bad" if (lacking or r) else "ok")
    steps[-1]["r"] = r
    fitness = 0.5 * (1 - miss / c if c else 1) + 0.5 * (1 - r / p if p else 1)
    return {"steps": steps, "totals": {"p": p, "c": c, "m": miss, "r": r},
            "fitness": round(fitness, 4),
            "formula": f"½·(1 − {miss}/{c}) + ½·(1 − {r}/{p}) = {fitness:.4f}"}


# ---- causal footprint ------------------------------------------------------------------
def model_df_tree(tree):
    """Exact directly-follows relation of a process tree (pm4py), fast for any size."""
    import pm4py
    fp = pm4py.discover_footprints(tree)
    pairs = set(fp["sequence"]) | set(fp["parallel"])
    return pairs, set(fp["start_activities"]), set(fp["end_activities"]), False, fp.get("min_trace_length")


def model_df(net, im, fm, max_states=40000):
    """Directly-follows pairs the model allows (exploring its reachable markings,
    with silent steps in between), plus possible first and last activities."""
    pairs, starts, ends = set(), set(), set()
    start = (_key(im), None)
    seen = {start}
    q = deque([(Counter(im), None)])
    truncated = False
    fm_key = _key(fm)
    while q:
        if len(seen) > max_states:
            truncated = True
            break
        m, last = q.popleft()
        if _key(m) == fm_key and last:
            ends.add(last)
        for t in net.transitions:
            if not _enabled(t, m):
                continue
            nxt = _fire(t, m)
            if max(nxt.values(), default=0) > 3:  # unbounded (e.g. unsound Alpha net): cut off
                truncated = True
                continue
            if t.label is not None:
                if last is None:
                    starts.add(t.label)
                else:
                    pairs.add((last, t.label))
                state = (_key(nxt), t.label)
            else:
                state = (_key(nxt), last)
            if state not in seen:
                seen.add(state)
                q.append((nxt, state[1]))
    return pairs, starts, ends, truncated


def _relations(acts, pairs):
    rel = {}
    for a in acts:
        for b in acts:
            ab, ba = (a, b) in pairs, (b, a) in pairs
            rel[(a, b)] = "‖" if ab and ba else "→" if ab else "←" if ba else "#"
    return rel


def footprints(seqs, net, im, fm, mdf=None):
    log_pairs, log_start, log_end = set(), set(), set()
    for v in set(seqs.values):
        if not v:
            continue
        log_start.add(v[0])
        log_end.add(v[-1])
        log_pairs.update(zip(v, v[1:]))
    m_pairs, m_start, m_end, truncated = (mdf or model_df(net, im, fm))[:4]
    model_acts = {t.label for t in net.transitions if t.label is not None}
    log_acts = {a for v in seqs.values for a in v}
    acts = sorted(log_acts | model_acts)
    lr, mr = _relations(acts, log_pairs), _relations(acts, m_pairs)
    diff = [(a, b) for a in acts for b in acts if lr[(a, b)] != mr[(a, b)]]
    cells = len(acts) ** 2
    fit = 1 - len(diff) / cells if cells else 1.0
    # only pairs where the log does something the model forbids hurt fitness of a trace
    variants = []
    counts = Counter(seqs.values)
    for v, n in counts.most_common():
        bad = []
        if v and v[0] not in m_start:
            bad.append(f"starts with {v[0]}")
        for a, b in zip(v, v[1:]):
            if (a, b) not in m_pairs:
                bad.append(f"{a} → {b} ({mr.get((a, b), '#')} in model)")
        if v and v[-1] not in m_end:
            bad.append(f"ends with {v[-1]}")
        pairs = len(v) + 1
        variants.append({"variant": SEP.join(v), "cases": n, "violations": len(bad), "pairs checked": pairs,
                         "fitness": round(1 - len(bad) / pairs, 3), "details": bad})
    short = {a: f"A{i}" for i, a in enumerate(acts, 1)}
    return {
        "acts": [{"id": short[a], "name": a} for a in acts],
        "log": [[lr[(a, b)] for b in acts] for a in acts],
        "model": [[mr[(a, b)] for b in acts] for a in acts],
        "diff": [[short[a], short[b], lr[(a, b)], mr[(a, b)], a, b] for a, b in diff],
        "summary": {"footprint fitness": round(fit, 4), "differing cells": len(diff), "cells": cells,
                    "activities": len(acts),
                    "fitting cases %": round(100 * sum(x["cases"] for x in variants if not x["violations"])
                                             / max(1, sum(x["cases"] for x in variants)), 1)},
        "formula": f"1 − {len(diff)} differing cells / {cells} cells = {fit:.4f}",
        "variants": variants, "truncated": truncated,
        "log_pairs": len(log_pairs), "model_pairs": len(m_pairs),
    }


# ---- alignments --------------------------------------------------------------------------
def align_steps(result, trace, net, names, shortest=None):
    by_label = {}
    for t in net.transitions:
        if t.label is not None:
            by_label.setdefault(t.label, t)
    moves = []
    for lg, md in result["alignment"]:
        if lg == ">>" and md is None:
            moves.append({"log": "≫", "model": "τ", "type": "silent", "cost": 0, "t": None,
                          "why": "Invisible routing step of the model: free."})
        elif lg != ">>" and md != ">>":
            moves.append({"log": lg, "model": md, "type": "sync", "cost": 0,
                          "t": names.get(by_label.get(md)), "why": "Log and model agree: free."})
        elif lg != ">>":
            moves.append({"log": lg, "model": "≫", "type": "log", "cost": 1, "t": None,
                          "why": "Done in the log but the model cannot do it here: extra step, cost 1."})
        else:
            moves.append({"log": "≫", "model": md, "type": "model", "cost": 1,
                          "t": names.get(by_label.get(md)),
                          "why": "The model needs this step but the log skipped it: cost 1."})
    dev = int(result["cost"])
    short = result.get("shortest")
    if short is None:
        short = shortest if shortest is not None else 0
    worst = len(trace) + short
    return {"moves": moves, "deviations": int(dev), "worst": int(worst), "fitness": round(result["fitness"], 4),
            "formula": f"1 − {dev} deviations / {worst} (trace length {len(trace)} + shortest model run "
                       f"{worst - len(trace)}) = {result['fitness']:.4f}"}


def footprint_walk(trace, mdf):
    """Check one trace pair by pair against the model's directly-follows relation."""
    m_pairs, m_start, m_end = mdf[:3]
    steps = []
    if trace:
        ok = trace[0] in m_start
        steps.append({"pair": f"▶ start → {trace[0]}", "model": "can start" if ok else "cannot start here",
                      "ok": ok})
    for a, b in zip(trace, trace[1:]):
        ab, ba = (a, b) in m_pairs, (b, a) in m_pairs
        rel = "‖ (parallel)" if ab and ba else "→ (causal)" if ab else "← (reverse order only)" if ba else "# (never adjacent)"
        steps.append({"pair": f"{a} → {b}", "model": rel, "ok": ab})
    if trace:
        ok = trace[-1] in m_end
        steps.append({"pair": f"{trace[-1]} → end ■", "model": "can end" if ok else "cannot end here", "ok": ok})
    bad = sum(not s["ok"] for s in steps)
    n = len(steps)
    return {"steps": steps, "violations": bad,
            "fitness": round(1 - bad / n, 4) if n else 1.0,
            "formula": f"1 − {bad} violating pairs / {n} pairs = {1 - bad / n if n else 1:.4f}"}
