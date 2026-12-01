from itertools import combinations

from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

from domain.gower import matrix

CUT_DISTANCE = 0.16


def pairs(records):
    distances = matrix(records)
    tree = linkage(squareform(distances), method="complete")
    labels = fcluster(tree, t=CUT_DISTANCE, criterion="distance")
    normalized = {}
    for label in labels:
        normalized.setdefault(label, len(normalized) + 1)
    candidates = []
    for i, j in combinations(range(len(records)), 2):
        a, b = records[i], records[j]
        if labels[i] != labels[j] or a["side"] == b["side"] or a["shade"] != b["shade"]:
            continue
        main, accent = (a, b) if a["side"] == "main" else (b, a)
        candidates.append((main["code"], accent["code"], normalized[labels[i]], float(distances[i, j])))
    return len(normalized), candidates
