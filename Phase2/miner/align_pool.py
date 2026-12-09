"""Process-tree alignments in worker processes, started right after discovery.

One trace of 90 steps takes ~12 s to align on a big tree and Python runs one
search at a time, so a whole log took about a minute. Here every variant is
aligned in a pool of worker processes, longest first, as soon as a model is
discovered: by the time the user opens ALIGNMENTS most results are ready, and
the walkthroughs reuse them instead of searching again.
"""
import os
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

SKIP = ">>"
_LOCK = threading.Lock()
_POOL = None
_TREE = None   # the tree the cached jobs belong to
_JOBS = {}     # trace tuple -> Future


def _workers():
    return max(1, min(3, (os.cpu_count() or 2) - 1))


def _warm():
    import pm4py  # noqa: F401  (workers pay the ~10 s import once, not per model)
    return 0


def warm_up():
    """Start the worker processes in the background (called at server start)."""
    global _POOL
    with _LOCK:
        if _POOL is None:
            _POOL = ProcessPoolExecutor(max_workers=_workers())
            for _ in range(_workers()):
                _POOL.submit(_warm)


def align_one(tree, trace):
    """Runs in a worker: align one trace (tuple of labels) on the tree.
    Returns plain data so nothing tied to the tree object goes back."""
    import warnings
    warnings.filterwarnings("ignore")
    os.environ["TQDM_DISABLE"] = "1"
    from pm4py.objects.log.obj import Event, EventLog, Trace
    from pm4py.algo.conformance.alignments.process_tree import algorithm as tree_align
    t = Trace()
    for a in trace:
        t.append(Event({"concept:name": a}))
    d = tree_align.apply(EventLog([t]), tree)[0]
    moves = []
    for lg, md in d["alignment"]:
        if md != SKIP:
            md = getattr(md, "label", md)
        moves.append((lg, md))
    dev = sum(1 for lg, md in moves
              if (lg != SKIP and md == SKIP) or (lg == SKIP and md is not None and md != SKIP))
    return {"alignment": moves, "cost": dev, "fitness": d["fitness"], "shortest": None}


def start(tree, traces):
    """Queue alignments of `traces` on `tree`; a new tree cancels the old queue."""
    global _TREE, _JOBS
    warm_up()
    with _LOCK:
        if tree is not _TREE:
            for f in _JOBS.values():
                f.cancel()
            _TREE, _JOBS = tree, {}
        for tr in sorted(set(map(tuple, traces)), key=len, reverse=True):
            if tr not in _JOBS:
                _JOBS[tr] = _POOL.submit(align_one, tree, tr)


def results(tree, traces):
    """Alignment dicts for `traces` (waits for the ones still running)."""
    global _POOL
    traces = [tuple(t) for t in traces]
    try:
        start(tree, traces)
        with _LOCK:
            jobs = [_JOBS[t] for t in traces]
        return [f.result() for f in jobs]
    except BrokenProcessPool:
        with _LOCK:
            _POOL = None
            _JOBS.clear()
        return [align_one(tree, t) for t in traces]  # fall back to this process


def progress(tree):
    with _LOCK:
        if tree is not _TREE or not _JOBS:
            return None
        return sum(f.done() for f in _JOBS.values()), len(_JOBS)
