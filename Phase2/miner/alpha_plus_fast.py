"""Fixed drop-in for pm4py's Alpha+ `processing` step.

pm4py's Alpha+ merges candidate place pairs (A, B) without checking that every
a -> b in the merged pair is a causal relation, the rule the Alpha algorithm
(and pm4py's own classic Alpha) applies. It therefore keeps invalid pairs,
whose number explodes with many activities: on a 90-step website log it
never finished. This version applies the Alpha rule: a place (A, B) needs
a -> b for all a in A, b in B, a # a' within A and b # b' within B, and
only maximal pairs become places. Loop pre- and post-processing are pm4py's.
"""
import time
from functools import lru_cache

from pm4py.algo.discovery.alpha.variants import plus as _plus
from pm4py.objects.petri_net.obj import Marking, PetriNet
from pm4py.objects.petri_net.utils.petri_utils import add_arc_from_to


def processing(log, causal, follows):
    labels, start_activities, end_activities = set(), set(), set()
    for trace in log:
        start_activities.add(trace[0])
        end_activities.add(trace[len(trace) - 1])
        labels.update(trace)
    labels = list(labels)

    @lru_cache(maxsize=None)
    def sharp(a, b):
        return bool(_plus.get_sharp_relation(follows, a, b))

    def sharp_sets(s1, s2):
        return all(sharp(a, b) for a in s1 for b in s2)

    causal_pairs = {(a, b) for a, bs in causal.items() for b in bs}

    def all_causal(A, B):
        return all((a, b) in causal_pairs for a in A for b in B)

    pairs, seen = [], set()

    def add(a, b):
        key = (frozenset(a), frozenset(b))
        if key not in seen:
            seen.add(key)
            pairs.append((set(a), set(b)))

    for key, element in causal.items():
        for item in element:
            if sharp(key, key) and sharp(item, item):
                pairs.append(({key}, {item}))  # pm4py keeps duplicates here
                seen.add((frozenset({key}), frozenset({item})))

    i = 0
    while i < len(pairs):
        t1 = pairs[i]
        j = i
        while j < len(pairs):
            t2 = pairs[j]
            if t1 != t2 and (t1[0] <= t2[0] or t1[1] <= t2[1]):
                if sharp_sets(t1[0], t2[0]) and sharp_sets(t1[1], t2[1]):
                    A, B = t1[0] | t2[0], t1[1] | t2[1]
                    if all_causal(A, B):
                        add(A, B)
            j += 1
        i += 1

    # maximal pairs only: a pair inside a bigger one is dropped
    uniq = {(frozenset(a), frozenset(b)) for a, b in pairs}
    cleaned = [p for p in pairs
               if not any((p[0] < a and p[1] <= b) or (p[0] <= a and p[1] < b) for a, b in uniq)]

    net = PetriNet("alpha_plus_net_" + str(time.time()))
    tr = {}
    for label in labels:
        hidden = label in ("artificial_start", "artificial_end")
        tr[label] = PetriNet.Transition(label, None if hidden else label)
        net.transitions.add(tr[label])
    src = _plus.add_source(net, start_activities, tr)
    sink = _plus.add_sink(net, end_activities, tr)
    done = set()
    for pair in cleaned:
        k = (frozenset(pair[0]), frozenset(pair[1]))
        if k in done:
            continue  # pm4py would add a duplicate place for a duplicate pair
        done.add(k)
        place = PetriNet.Place(str(pair))
        net.places.add(place)
        for a in pair[0]:
            add_arc_from_to(tr[a], place, net)
        for b in pair[1]:
            add_arc_from_to(place, tr[b], net)
    return net, Marking({src: 1}), Marking({sink: 1}), cleaned


def install():
    _plus.processing = processing
