"""Graphviz DOT for Petri nets and directly-follows graphs.

Only DOT text is produced; the browser draws it with Viz.js (static/vendor), so the
Graphviz program does not need to be installed.
"""

ACCENT = "#111111"
DEVIATION = "#E61919"
FONT = "Courier New"


def _q(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _shade(value, vmax):
    """White → blue fill for frequency."""
    if not vmax or not value:
        return "#F4F4F0"
    k = min(1.0, value / vmax)
    # paper (#F4F4F0) -> warm grey (#B8B6AE): heavier = more frequent
    r = int(0xF4 - k * (0xF4 - 0xB8))
    g = int(0xF4 - k * (0xF4 - 0xB6))
    b = int(0xF0 - k * (0xF0 - 0xAE))
    return f"#{r:02x}{g:02x}{b:02x}"


def petri_net_dot(net, im, fm, frequency=None, problems=None, rankdir="LR", names=None):
    """frequency: {label or transition: count} to shade transitions.
    problems: {label: count} of deviations (e.g. skipped by the log) to outline in red."""
    frequency = frequency or {}
    problems = problems or {}
    ids = {}

    def nid(obj, prefix):
        if names and obj in names:
            return _q(names[obj])
        if obj not in ids:
            ids[obj] = f"{prefix}{len(ids)}"
        return ids[obj]

    freq_by_label = {}
    for k, v in frequency.items():
        lab = getattr(k, "label", k)
        if lab is not None:
            freq_by_label[lab] = freq_by_label.get(lab, 0) + v
    vmax = max(freq_by_label.values(), default=0)

    lines = [f"digraph G {{ rankdir={rankdir}; bgcolor=transparent; nodesep=0.35; ranksep=0.45;",
             'node [fontname="Courier New", fontsize=11, color="#111111", penwidth=1.5]; edge [color="#111111", arrowsize=0.7, penwidth=1.2];']
    from miner.walk import canonical_order
    places, transitions = canonical_order(net, im)
    pos = {n: i for i, n in enumerate(places + transitions)}
    for p in places:
        tokens = ""
        if p in im:
            tokens = "●"
        elif p in fm:
            tokens = "■"
        style = 'penwidth=3, color="#111111"' if p in im else ('penwidth=3, color="#E61919"' if p in fm else "")
        xl = f", xlabel={_q(names[p])}, fontcolor=\"#111111\"" if names and p in names else ""
        lines.append(f'{nid(p, "p")} [shape=circle, width=0.35, fixedsize=true, label={_q(tokens)}, '
                     f'fontsize=14{xl} {"," if style else ""} {style}];')
    for t in transitions:
        if t.label is None:
            xl = f", xlabel={_q(names[t])}" if names and t in names else ""
            lines.append(f'{nid(t, "t")} [shape=box, label="", width=0.12, height=0.4, '
                         f'style=filled, fillcolor="#111111"{xl}];')
            continue
        n = freq_by_label.get(t.label, 0)
        label = (f"{names[t]} · " if names and t in names else "") + t.label + (f"\n{n}" if n else "")
        extra = ""
        if problems.get(t.label):
            extra = f', color="{DEVIATION}", penwidth=2.5, xlabel={_q(f"skipped {problems[t.label]}×")}, fontcolor="{DEVIATION}"'
        lines.append(f'{nid(t, "t")} [shape=box, style="filled", fillcolor="{_shade(n, vmax)}", '
                     f'label={_q(label)}{extra}];')
    for a in sorted(net.arcs, key=lambda a: (pos.get(a.source, 0), pos.get(a.target, 0))):
        w = f', label="{a.weight}"' if getattr(a, "weight", 1) != 1 else ""
        lines.append(f"{nid(a.source, 'p' if a.source in net.places else 't')} -> "
                     f"{nid(a.target, 'p' if a.target in net.places else 't')}{w};")
    lines.append("}")
    return "\n".join(lines)


def dfg_dot(dfg, start, end, min_edge=1, rankdir="LR"):
    """Directly-follows graph; edges below min_edge cases are hidden."""
    edges = {k: v for k, v in dfg.items() if v >= min_edge}
    acts = {a for e in edges for a in e} | set(start) | set(end)
    act_freq = {}
    for (a, b), v in dfg.items():
        act_freq[b] = act_freq.get(b, 0) + v
    for a, v in start.items():
        act_freq[a] = act_freq.get(a, 0) + v
    vmax = max(act_freq.values(), default=1)
    emax = max(edges.values(), default=1)
    ids = {a: f"a{i}" for i, a in enumerate(sorted(acts))}
    lines = [f"digraph G {{ rankdir={rankdir}; bgcolor=transparent; nodesep=0.3; ranksep=0.4;",
             'node [fontname="Courier New", fontsize=11, shape=box, style="filled", color="#111111", penwidth=1.5]; '
             'edge [fontname="Courier New", fontsize=9, color="#111111", arrowsize=0.7];',
             '__start [shape=circle, label="", width=0.25, style=filled, fillcolor="#111111"];',
             '__end [shape=doublecircle, label="", width=0.2, style=filled, fillcolor="#E61919"];']
    for a, i in ids.items():
        f = act_freq.get(a, 0)
        text = f"{a}\n{f}"
        lines.append(f'{i} [label={_q(text)}, fillcolor="{_shade(f, vmax)}"];')
    for a, v in start.items():
        if a in ids:
            lines.append(f'__start -> {ids[a]} [label="{v}", style=dashed];')
    for a, v in end.items():
        if a in ids:
            lines.append(f'{ids[a]} -> __end [label="{v}", style=dashed];')
    for (a, b), v in edges.items():
        pw = 0.8 + 3.2 * v / emax
        lines.append(f'{ids[a]} -> {ids[b]} [label="{v}", penwidth={pw:.2f}];')
    lines.append("}")
    return "\n".join(lines)


OPERATORS = {"SEQUENCE": ("→", "sequence: children in order, left to right"),
             "XOR": ("×", "exclusive choice: exactly one child"),
             "PARALLEL": ("∧", "parallel: all children, any order / interleaved"),
             "LOOP": ("↺", "loop: do the first child, then optionally the second and the first again"),
             "OR": ("∨", "inclusive choice: one or more children"),
             "INTERLEAVING": ("↔", "interleaving: all children, one at a time")}


def process_tree_dot(tree):
    """Process tree (Inductive Miner) as a top-down Graphviz tree."""
    lines = ['digraph T { rankdir=TB; bgcolor=transparent; nodesep=0.25; ranksep=0.5; ordering=out;',
             'node [fontname="Courier New", fontsize=11, color="#111111", penwidth=1.5]; '
             'edge [color="#111111", arrowhead=none, penwidth=1.2];']
    counter = [0]
    used = set()

    def walk(node):
        counter[0] += 1
        nid = f"n{counter[0]}"
        if node.operator is not None:
            name = getattr(node.operator, "name", str(node.operator))
            sym = OPERATORS.get(name, (str(node.operator), ""))[0]
            used.add(name)
            lines.append(f'{nid} [shape=circle, width=0.45, fixedsize=true, style=filled, fillcolor="#111111", '
                         f'fontcolor="#F4F4F0", fontsize=18, label={_q(sym)}, tooltip={_q(name.lower())}];')
        elif node.label is None:
            lines.append(f'{nid} [shape=box, style="filled", fillcolor="#EAE8E3", color="#5b5a55", '
                         f'fontcolor="#5b5a55", label="τ", tooltip="silent step (skip)"];')
        else:
            lines.append(f'{nid} [shape=box, style="filled", fillcolor="#F4F4F0", label={_q(node.label)}];')
        for ch in node.children:
            lines.append(f"{nid} -> {walk(ch)};")
        return nid

    walk(tree)
    lines.append("}")
    legend = [{"symbol": OPERATORS[k][0], "operator": k.lower(), "meaning": OPERATORS[k][1]}
              for k in OPERATORS if k in used]
    return "\n".join(lines), legend
