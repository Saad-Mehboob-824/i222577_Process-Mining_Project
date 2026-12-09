"""Conformance checking: token-based replay, alignments and the four quality dimensions.

Replay and alignments are computed once per *variant* (unique activity
sequence) and then weighted by how many cases follow it. A desktop log with
thousands of cases usually has far fewer variants, so this keeps alignments
tractable on large logs.
"""
from collections import Counter

import pandas as pd
import pm4py
from pm4py.objects.log.obj import Event, EventLog, Trace

SKIP = ">>"


def variant_log(seqs):
    """seqs: Series case_id -> tuple(activities). Returns (EventLog, variants, counts)."""
    counts = Counter(seqs.values)
    variants = list(counts)
    log = EventLog()
    for i, v in enumerate(variants):
        trace = Trace(attributes={"concept:name": f"variant-{i + 1}"})
        for a in v:
            trace.append(Event({"concept:name": a}))
        log.append(trace)
    return log, variants, [counts[v] for v in variants]


# ---- token-based replay -----------------------------------------------------
def token_replay(seqs, net, im, fm):
    log, variants, counts = variant_log(seqs)
    res = pm4py.conformance_diagnostics_token_based_replay(log, net, im, fm)
    rows, fired = [], Counter()
    m = c = r = p = 0
    for v, n, d in zip(variants, counts, res):
        m += n * d["missing_tokens"]; c += n * d["consumed_tokens"]
        r += n * d["remaining_tokens"]; p += n * d["produced_tokens"]
        for t in d.get("activated_transitions", []):
            fired[t] += n
        rows.append({
            "variant": " → ".join(v), "cases": n, "fit": d["trace_is_fit"],
            "fitness": round(d["trace_fitness"], 3),
            "missing": d["missing_tokens"], "remaining": d["remaining_tokens"],
            "consumed": d["consumed_tokens"], "produced": d["produced_tokens"],
            "problem activities": ", ".join(sorted({t.label for t in d.get("transitions_with_problems", []) if t.label})),
        })
    fitness = 0.5 * (1 - m / c if c else 1) + 0.5 * (1 - r / p if p else 1)
    total = sum(counts)
    fit_cases = sum(n for n, d in zip(counts, res) if d["trace_is_fit"])
    summary = {
        "log fitness": round(fitness, 4),
        "fitting cases %": round(100 * fit_cases / total, 1) if total else 0,
        "missing tokens": m, "remaining tokens": r, "consumed": c, "produced": p,
    }
    table = pd.DataFrame(rows).sort_values("cases", ascending=False)
    return summary, table, fired, dict(zip(variants, res))


# ---- alignments -------------------------------------------------------------
def use_tree(net):
    """Exact A* on the Petri net is too slow for big models (tens of activities, many
    silent steps): then search the process tree instead. Fast, but on some traces
    it reports one or two deviations more than the true optimum."""
    visible = sum(1 for t in net.transitions if t.label is not None)
    return visible > 40 or len(net.places) > 80


def align_log(log, net, im, fm, tree=None):
    """Optimal alignments of every trace in `log`, one dict per trace:
    alignment [(log label | '>>', model label | '>>' | None for a silent step)], cost
    (number of deviations), fitness, and the shortest model run length if known.

    With a process tree (Inductive Miner) the tree is searched directly, which is
    exact and much faster than the Petri net on large models."""
    if tree is not None and use_tree(net):
        from miner import align_pool
        return align_pool.results(tree, [[e["concept:name"] for e in t] for t in log])
    res = pm4py.conformance_diagnostics_alignments(log, net, im, fm)
    out = []
    for d in res:
        if d is None:
            out.append(None)
            continue
        out.append({"alignment": d["alignment"], "cost": d["cost"] // 10000, "fitness": d["fitness"],
                    "shortest": d.get("bwc", 0) // 10000 - len([a for a, _ in d["alignment"] if a != SKIP])})
    return out


def alignments(seqs, net, im, fm, max_variants=None, tree=None):
    """Optimal alignments per variant. Moves:
    sync (log & model agree), log move (in the log, not allowed by the model),
    model move (required by the model, missing from the log)."""
    log, variants, counts = variant_log(seqs)
    if max_variants and len(variants) > max_variants:
        order = sorted(range(len(variants)), key=lambda i: -counts[i])[:max_variants]
        variants = [variants[i] for i in order]
        counts = [counts[i] for i in order]
        log = EventLog([log[i] for i in order])
    res = align_log(log, net, im, fm, tree)

    rows, log_moves, model_moves, sync = [], Counter(), Counter(), Counter()
    for v, n, d in zip(variants, counts, res):
        if d is None:
            rows.append({"variant": " → ".join(v), "cases": n, "fitness": None,
                         "cost": None, "deviations": "alignment failed"})
            continue
        devs = []
        for log_lab, model_lab in d["alignment"]:
            if log_lab != SKIP and model_lab != SKIP:
                sync[log_lab] += n
            elif log_lab != SKIP:  # log move
                log_moves[log_lab] += n
                devs.append(f"+{log_lab}")
            elif model_lab is not None:  # visible model move (silent ones are fine)
                model_moves[model_lab] += n
                devs.append(f"−{model_lab}")
        rows.append({
            "variant": " → ".join(v), "cases": n, "fitness": round(d["fitness"], 3),
            "cost": d["cost"], "deviations": "; ".join(devs) or "none",
            "alignment": "  ".join(_move_str(a, b) for a, b in d["alignment"] if not (a == SKIP and b is None)),
        })
    table = pd.DataFrame(rows).sort_values("cases", ascending=False)
    ok = table["fitness"].notna()
    w = table.loc[ok, "cases"]
    summary = {
        "average fitness": round(float((table.loc[ok, "fitness"] * w).sum() / w.sum()), 4) if w.sum() else None,
        "fitting cases %": round(100 * float(w[table.loc[ok, "fitness"] == 1].sum()) / float(w.sum()), 1) if w.sum() else None,
        "variants aligned": int(ok.sum()),
        "cases covered": int(w.sum()),
    }
    moves = pd.DataFrame(
        [{"activity": a, "synchronous": sync[a], "log moves (extra)": log_moves[a],
          "model moves (skipped)": model_moves[a]}
         for a in sorted(set(sync) | set(log_moves) | set(model_moves))]
    )
    if not moves.empty:
        moves = moves.sort_values(["log moves (extra)", "model moves (skipped)"], ascending=False)
    return summary, table, moves, model_moves, log_moves


def _move_str(log_lab, model_lab):
    if log_lab == SKIP:
        return f"[−{model_lab}]"
    if model_lab == SKIP:
        return f"[+{log_lab}]"
    return log_lab


# ---- quality dimensions -----------------------------------------------------
def quality(log_df, net, im, fm, use_alignments=False):
    """Fitness, precision, generalization and simplicity of the model."""
    out = {}
    try:
        f = pm4py.fitness_alignments(log_df, net, im, fm) if use_alignments else \
            pm4py.fitness_token_based_replay(log_df, net, im, fm)
        out["fitness"] = round(f.get("log_fitness", f.get("average_trace_fitness", 0)), 4)
    except Exception as exc:
        out["fitness"] = f"error: {exc}"
    try:
        p = pm4py.precision_alignments(log_df, net, im, fm) if use_alignments else \
            pm4py.precision_token_based_replay(log_df, net, im, fm)
        out["precision"] = round(p, 4)
    except Exception as exc:
        out["precision"] = f"error: {exc}"
    try:
        out["generalization"] = round(pm4py.generalization_tbr(log_df, net, im, fm), 4)
    except Exception as exc:
        out["generalization"] = f"error: {exc}"
    try:
        out["simplicity"] = round(pm4py.simplicity_petri_net(net, im, fm), 4)
    except Exception as exc:
        out["simplicity"] = f"error: {exc}"
    return out
