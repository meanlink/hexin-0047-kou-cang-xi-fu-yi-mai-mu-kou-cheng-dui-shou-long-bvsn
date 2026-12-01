"""Mixed nominal and normalized physical comparisons for the trim sorter."""
from itertools import combinations

import numpy as np

SPAN_MM = {"gap_mm": 4, "width_mm": 8}


def gower(left, right):
    sizes = [min(1, float(abs(left[field] - right[field])) / span)
             for field, span in SPAN_MM.items()]
    matches = [float(left[key] != right[key]) for key in ("shade", "contour")]
    return sum(sizes + matches) / 4


def matrix(records):
    n = len(records)
    distances = np.zeros((n, n))
    for i, j in combinations(range(n), 2):
        distances[i, j] = distances[j, i] = gower(records[i], records[j])
    return distances
