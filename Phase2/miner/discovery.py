"""Process discovery: Alpha, Alpha+ and Inductive Miner (all via pm4py)."""
import pm4py

ALGORITHMS = {
    "alpha": "Alpha Miner",
    "alpha_plus": "Alpha+ Miner",
    "inductive": "Inductive Miner",
}


def im_variant(log_df, choice="auto"):
    """Exact IM works on the traces and can take tens of seconds on long, varied
    traces with many distinct steps. IMf (noise 0.2) prunes rare behaviour while it
    splits the log: a few seconds, and a far tighter model. IMd (on the
    directly-follows graph) is instant but on unstructured logs gives a loose
    "flower" model. auto: IM for small logs, IMf for big ones."""
    if choice in ("IM", "IMf", "IMd"):
        return choice
    acts = log_df["concept:name"].nunique()
    variants = log_df.groupby("case:concept:name")["concept:name"].agg(tuple).drop_duplicates()
    size = sum(len(v) for v in variants)
    return "IMf" if acts > 40 or size > 800 else "IM"


ALPHA_PLUS_FAST_ABOVE = 30  # distinct steps; see discover()
AUTO_NOISE = 0.2  # noise used when auto picks IMf and the slider is left at 0


def discover(log_df, algorithm, noise_threshold=0.0, variant="IM"):
    """Discover a Petri net from a pm4py-format DataFrame.

    Returns (net, initial_marking, final_marking, process_tree_or_None).
    noise_threshold only applies to the Inductive Miner (IMf): 0 = IM, which
    guarantees perfect fitness; higher values drop infrequent behaviour.
    """
    if algorithm == "alpha":
        net, im, fm = pm4py.discover_petri_net_alpha(log_df)
        return net, im, fm, None
    if algorithm == "alpha_plus":
        # Alpha+ adds handling for length-1 and length-2 loops (a→a, a→b→a).
        # pm4py's Alpha+ never finishes on logs with many distinct steps (it skips the
        # Alpha "all a -> b causal" check and its candidate places explode): above 30
        # steps use the corrected pair builder; small logs keep pm4py's result.
        from pm4py.algo.discovery.alpha.variants import plus
        from miner import alpha_plus_fast
        orig = plus.processing
        if log_df["concept:name"].nunique() > ALPHA_PLUS_FAST_ABOVE:
            plus.processing = alpha_plus_fast.processing
        try:
            net, im, fm = pm4py.discover_petri_net_alpha_plus(log_df)
        finally:
            plus.processing = orig
        return net, im, fm, None
    if algorithm == "inductive" and variant == "IMd":
        from pm4py.algo.discovery.inductive import algorithm as ind
        tree = ind.apply(pm4py.discover_dfg_typed(log_df), variant=ind.Variants.IMd)
        net, im, fm = pm4py.convert_to_petri_net(tree)
        return net, im, fm, tree
    if algorithm == "inductive":
        tree = pm4py.discover_process_tree_inductive(log_df, noise_threshold=noise_threshold)
        net, im, fm = pm4py.convert_to_petri_net(tree)
        return net, im, fm, tree
    raise ValueError(algorithm)


def directly_follows(log_df):
    """(dfg, start_activities, end_activities) with frequencies."""
    return pm4py.discover_dfg(log_df)


def model_stats(net, im, fm, algorithm=None):
    visible = [t for t in net.transitions if t.label is not None]
    stats = {
        "places": len(net.places),
        "transitions": len(visible),
        "silent transitions": len(net.transitions) - len(visible),
        "arcs": len(net.arcs),
    }
    if algorithm == "inductive":
        # Guaranteed by construction; the generic check can take very long on
        # models with a lot of concurrency, so it is skipped.
        stats["sound (WF-net)"] = "yes (guaranteed by IM)"
        return stats
    try:
        stats["sound (WF-net)"] = bool(pm4py.check_soundness(net, im, fm)[0])
    except Exception:
        stats["sound (WF-net)"] = "n/a"
    return stats
