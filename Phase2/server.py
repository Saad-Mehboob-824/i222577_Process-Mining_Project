"""Phase 2 v1 server: a small JSON API over the miner + the static UI.

Run:  ..\\Phase2\\.venv\\Scripts\\python.exe server.py   (then open http://localhost:8520)
Bound to 127.0.0.1 only: the logs never leave this PC.
"""
import json
import sys
import threading
import traceback
import warnings
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from miner import pipeline as P  # noqa: E402
from miner.isolation import ACT, CASE  # noqa: E402
from miner import walk as W  # noqa: E402

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8520
LOCK = threading.Lock()
STATE = {"df": None, "loaded": [], "log": None, "params": None, "model": None}


def _pm4py():
    # pm4py takes ~10 s to import; it is loaded in the background at start-up.
    from miner import conformance, discovery, isolation, viz
    return discovery, conformance, isolation, viz


threading.Thread(target=_pm4py, daemon=True).start()


# ---- API ---------------------------------------------------------------------------
LOG_DIRS = {"real": ROOT.parent / "Phase1" / "logs",
            "added": ROOT.parent / "Phase1" / "logs added" / "logs"}


def _log_mode():
    from miner import loading
    return next((k for k, v in LOG_DIRS.items() if v.resolve() == loading.PHASE1_LOGS.resolve()), "other")


def api_sources(_):
    return {**P.sources(), "loaded": STATE["loaded"], "alt": _log_mode() == "added"}


def api_logdir(p):
    """Switch between the real Phase 1 logs and 'logs added' (no restart needed)."""
    from miner import loading
    mode = p.get("set") or ("real" if _log_mode() == "added" else "added")
    if mode not in LOG_DIRS or not LOG_DIRS[mode].exists():
        raise ValueError("No such log folder.")
    loading.PHASE1_LOGS = LOG_DIRS[mode]
    STATE.update(df=None, loaded=[], log=None, params=None, model=None)
    return {"alt": mode == "added"}


def api_progress(_):
    """Alignment progress for the current model (read without the lock)."""
    m = STATE["model"]
    if not m or m.get("tree") is None:
        return {"done": 0, "total": 0}
    from miner import align_pool
    done, total = align_pool.progress(m["tree"]) or (0, 0)
    return {"done": done, "total": total}


def api_load(p):
    ids = p.get("ids") or []
    if not ids:
        raise ValueError("Pick at least one log.")
    STATE.update(df=P.load(ids), loaded=ids, log=None, model=None)
    df = STATE["df"]
    return {"events": int(len(df)), "apps": P.apps(df),
            "from": str(df["timestamp"].min())[:16], "to": str(df["timestamp"].max())[:16]}


def api_sites(p):
    return {"sites": P.sites(_df(), p["app"])}


def api_cases(p):
    log, info = P.build(_df(), p)
    STATE.update(log=log, params=p, model=None)
    out = P.summary(log, info)
    out["dfg"] = P.dfg(log, int(p.get("min_edge") or 1)) if not log.empty else ""
    return out


def api_case(p):
    return {"events": P.case_events(_log(), p["case"])}


def api_discover(p):
    discovery, conformance, isolation, viz = _pm4py()
    log = _log()
    exclude = set(map(str, p.get("exclude") or []))
    train = log[~log[CASE].astype(str).isin(exclude)]
    cov = float(p.get("coverage") or 100)
    if cov < 100:
        train = isolation.top_variants(train, coverage=cov)
    if train.empty:
        raise ValueError("No cases left to learn from.")
    algo = p.get("algorithm", "inductive")
    plog = isolation.to_pm4py(train)
    variant = discovery.im_variant(plog, p.get("im_variant") or "auto") if algo == "inductive" else None
    noise = float(p.get("noise") or 0)
    if variant == "IMf" and noise == 0:
        noise = discovery.AUTO_NOISE
    if variant == "IM" and noise > 0:
        variant = "IMf"  # the noise slider was moved: that is IMf
    net, im, fm, tree = discovery.discover(plog, algo, noise, variant or "IM")
    stats = discovery.model_stats(net, im, fm, algo)
    names = W.node_names(net, im, fm)
    STATE["model"] = {"net": net, "im": im, "fm": fm, "algo": algo, "names": names, "mdf": None,
                      "sound": stats.get("sound (WF-net)"), "tree": tree}
    if tree is not None and conformance.use_tree(net):
        # Align every variant in worker processes now, while the user reads the model.
        from miner import align_pool
        align_pool.start(tree, [v for v, _ in _variants()[1]])
    freq = train[ACT].value_counts().to_dict()
    tree_dot, legend = viz.process_tree_dot(tree) if tree is not None else ("", [])
    return {"dot": viz.petri_net_dot(net, im, fm, frequency=freq, names=names), "stats": stats,
            "tree_dot": tree_dot, "tree_legend": legend, "tree_text": str(tree) if tree is not None else "",
            "algorithm": discovery.ALGORITHMS[algo] + (f" ({variant}{f', noise {noise:.2f}' if variant == 'IMf' else ''})" if variant else ""),
            "im_variant": variant, "noise": noise,
            "trained_on": int(train[CASE].nunique()),
            "excluded": sorted(exclude)}


def _variants():
    """Variants of the current log, most frequent first: [(sequence, [case ids])]."""
    _, _, isolation, _ = _pm4py()
    _, seqs = isolation.variants(_log())
    groups = {}
    for case, v in seqs.items():
        groups.setdefault(v, []).append(str(case))
    return seqs, sorted(groups.items(), key=lambda kv: -len(kv[1]))


def _model():
    m = STATE["model"]
    if not m:
        raise ValueError("Discover a model first.")
    return m


def _index(rows, order):
    pos = {" → ".join(v): i for i, (v, _) in enumerate(order)}
    for r in rows:
        r["i"] = pos.get(r.get("variant"))
    return rows


def api_conformance(p):
    discovery, conformance, isolation, viz = _pm4py()
    m = _model()
    seqs, order = _variants()
    method = p.get("method", "tbr")
    net, im, fm, names = m["net"], m["im"], m["fm"], m["names"]
    if method == "tbr":
        summary, table, fired, res = conformance.token_replay(seqs, net, im, fm)
        bad = {v for v, d in res.items() if not d["trace_is_fit"]}
        cases = [str(c) for c, v in seqs.items() if v in bad]
        return {"summary": summary, "table": _index(P.records(table.head(80)), order), "cases": cases,
                "dot": viz.petri_net_dot(net, im, fm, frequency=fired, names=names)}
    if method == "footprint":
        if m["mdf"] is None:
            m["mdf"] = W.model_df_tree(m["tree"]) if m.get("tree") is not None else W.model_df(net, im, fm)
        fp = W.footprints(seqs, net, im, fm, mdf=m["mdf"])
        bad = {x["variant"] for x in fp["variants"] if x["violations"]}
        cases = [str(c) for c, v in seqs.items() if " → ".join(v) in bad]
        fp["variants"] = _index(fp["variants"][:80], order)
        return {**fp, "cases": cases, "dot": viz.petri_net_dot(net, im, fm, names=names)}
    if method == "align":
        _need_sound(m)
        summary, table, moves, model_moves, log_moves = conformance.alignments(
            seqs, net, im, fm, max_variants=int(p.get("max_variants") or 200), tree=m.get("tree"))
        bad = set(table.loc[table["fitness"].fillna(0) < 1, "variant"])
        cases = [str(c) for c, v in seqs.items() if " → ".join(v) in bad]
        engine = ("tree" if m.get("tree") is not None and conformance.use_tree(net) else "net")
        return {"summary": summary, "table": _index(P.records(table.head(80)), order), "engine": engine,
                "moves": P.records(moves.head(60)), "cases": cases,
                "dot": viz.petri_net_dot(net, im, fm, problems=dict(model_moves), names=names)}
    if method == "quality":
        return {"summary": conformance.quality(isolation.to_pm4py(_log()), net, im, fm)}
    raise ValueError(method)


def _need_sound(m):
    if m["algo"] != "inductive" and m["sound"] is not True:
        raise ValueError("This model is not a sound workflow net, so alignments are not defined. "
                         "Use token replay or footprints, or discover with the Inductive Miner.")


def api_walk(p):
    """Step-by-step working of one method on one variant."""
    m = _model()
    _, order = _variants()
    i = int(p.get("i") or 0)
    if not 0 <= i < len(order):
        raise ValueError("No such variant.")
    trace, cases = order[i]
    head = {"i": i, "trace": list(trace), "cases": cases[:50], "n_cases": len(cases)}
    net, im, fm, names = m["net"], m["im"], m["fm"], m["names"]
    method = p.get("method")
    if method == "tbr":
        return {**head, **W.token_walk(net, im, fm, trace, names)}
    if method == "footprint":
        if m["mdf"] is None:
            m["mdf"] = W.model_df_tree(m["tree"]) if m.get("tree") is not None else W.model_df(net, im, fm)
        return {**head, **W.footprint_walk(trace, m["mdf"])}
    if method == "align":
        _need_sound(m)
        import pm4py
        from miner.conformance import variant_log
        from miner import conformance
        import pandas as pd
        log, _, _ = variant_log(pd.Series([trace]))
        res = conformance.align_log(log, net, im, fm, m.get("tree"))[0]
        if res is None:
            raise ValueError("No alignment found for this variant.")
        shortest = None
        if m.get("tree") is not None:
            if m["mdf"] is None:
                m["mdf"] = W.model_df_tree(m["tree"])
            shortest = m["mdf"][4]
        return {**head, **W.align_steps(res, trace, net, names, shortest)}
    raise ValueError(method)


def _df():
    if STATE["df"] is None:
        raise ValueError("Load a log first.")
    return STATE["df"]


def _log():
    if STATE["log"] is None:
        raise ValueError("Pick an application first.")
    return STATE["log"]


ROUTES = {"/api/sources": api_sources, "/api/logdir": api_logdir, "/api/progress": api_progress, "/api/load": api_load, "/api/sites": api_sites,
          "/api/cases": api_cases, "/api/case": api_case, "/api/discover": api_discover,
          "/api/conformance": api_conformance, "/api/walk": api_walk}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT / "static"), **kw)

    def end_headers(self):
        # Always serve the current index.html / app.js: a cached old page mixed with a
        # new script breaks the app after every update.
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if "/api/" in str(args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))

    def _send(self, code, obj):
        body = json.dumps(obj, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _api(self, params):
        route = ROUTES.get(urlparse(self.path).path)
        if not route:
            return self._send(404, {"error": "not found"})
        try:
            if route in (api_sources, api_progress):
                self._send(200, route(params))
            else:
                with LOCK:
                    self._send(200, route(params))
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass  # the page was reloaded or closed before the answer arrived
        except Exception as exc:  # shown in the UI
            traceback.print_exc()
            try:
                self._send(400, {"error": str(exc)})
            except OSError:
                pass

    def do_GET(self):
        if self.path.startswith("/api/"):
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            return self._api(q)
        return super().do_GET()

    def do_POST(self):
        # Same-origin only: refuse requests a web page on another site could send.
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).hostname not in ("localhost", "127.0.0.1"):
            return self._send(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            params = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad JSON"})
        return self._api(params)


if __name__ == "__main__":
    class Server(ThreadingHTTPServer):
        # Python's default lets several processes share a port on Windows; requests
        # then land on random copies with different state. Refuse a second copy.
        allow_reuse_address = False

        def server_bind(self):
            import socket
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    try:
        srv = Server(("127.0.0.1", PORT), Handler)
        from miner import align_pool
        align_pool.warm_up()
    except OSError:
        print(f"Port {PORT} is in use: Phase 2 is probably already running. Open http://localhost:{PORT}")
        sys.exit(1)
    print(f"Phase 2 running at http://localhost:{PORT}  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
