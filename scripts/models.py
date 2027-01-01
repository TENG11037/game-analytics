"""Aggregate-only exploratory estimates. Nothing here assigns a label to an exported user."""

from __future__ import annotations

import math
from collections import Counter


def fraction(a, b, scale=1):
    return round(scale * a / b, 6) if b else None


def pct(a, b):
    return fraction(a, b, 100)


def wilson(n_yes, n):
    z = 1.95996398454
    p = n_yes / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    w = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return c - w, c + w


def fisher(a, n, b, m):
    """Two-sided conditional exact test, summing probabilities no larger than observed."""

    def log_binom(h, k):
        return math.lgamma(h + 1) - math.lgamma(k + 1) - math.lgamma(h - k + 1)

    def log_prob(i):
        return log_binom(n, i) + log_binom(m, a + b - i) - log_binom(n + m, a + b)

    bound = log_prob(a) + 1e-8
    support = range(max(0, a + b - m), min(n, a + b) + 1)
    return min(1.0, math.fsum(math.exp(p) for i in support if (p := log_prob(i)) <= bound))


def experiment(arms, control, excluded, horizon):
    """Compare two user-level conversion proportions, with a Newcombe score interval."""
    order = sorted(arms)
    if control:
        if control not in arms:
            raise ValueError("--control must match a variant in the report window")
        order.remove(control)
        order.insert(0, control)
    groups = [
        {
            "variant": k,
            "eligible": arms[k][0],
            "payers": arms[k][1],
            "conversion_pct": pct(arms[k][1], arms[k][0]),
        }
        for k in order
    ]
    result = {"groups": groups, "excluded": excluded, "days": horizon, "comparison": None}
    if len(groups) != 2 or not all(g["eligible"] for g in groups):
        return result
    (n, a), (m, b) = (arms[k] for k in order)
    p, q = a / n, b / m
    diff = q - p
    lp, hp = wilson(a, n)
    lq, hq = wilson(b, m)
    ci = [diff - math.hypot(q - lq, hp - p), diff + math.hypot(hq - q, p - lp)]
    pooled = (a + b) / (n + m)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n + 1 / m))
    if min(n, m) * min(pooled, 1 - pooled) < 5:
        method = "Fisher"
        prob = fisher(a, n, b, m)
    else:
        method = "z"
        prob = math.erfc(abs(diff / se) / math.sqrt(2))
    result["comparison"] = {
        "delta_pp": round(100 * diff, 4),
        "ci95_pp": [round(100 * v, 4) for v in ci],
        "method": method,
        "p_value": round(prob, 10),
    }
    return result


class Inactivity:
    """Historical 7-day inactivity forecast by recency and frequency, with forward validation."""

    def __init__(self, days):
        self.windows = [Counter(), Counter(), Counter()]
        self.end = days - 1
        self.enough_history = days >= 42

    def add(self, active):
        if not self.enough_history:
            return
        for gap, counts in zip((14, 7, 0), self.windows):
            cutoff = self.end - gap
            seen = [x for x in active if cutoff - 28 < x <= cutoff]
            if not seen:
                continue
            recency = cutoff - max(seen)
            key = (0 if recency < 3 else 1 if recency < 8 else 2, int(len(seen) >= 4))
            counts[key, "n"] += 1
            if gap and not any(cutoff < x <= cutoff + 7 for x in active):
                counts[key, "y"] += 1

    @staticmethod
    def forecast(train, test):
        n = sum(v for (_, kind), v in train.items() if kind == "n")
        prior = sum(v for (_, kind), v in train.items() if kind == "y") / n
        total = errors = baseline = expected = 0
        for (key, kind), count in test.items():
            if kind != "n":
                continue
            pred = (train[key, "y"] + 20 * prior) / (train[key, "n"] + 20)
            actual = test[key, "y"]
            expected += count * pred
            total += count
            errors += actual * (1 - pred) ** 2 + (count - actual) * pred**2
            baseline += actual * (1 - prior) ** 2 + (count - actual) * prior**2
        return total, expected, fraction(errors, total), fraction(baseline, total)

    def result(self):
        sizes = [sum(v for (_, k), v in c.items() if k == "n") for c in self.windows]
        result = {"available": False, "sample_sizes": sizes}
        if not self.enough_history or min(sizes[:2]) < 30 or not sizes[2]:
            return result
        train, valid, now = self.windows
        _, _, score, baseline = self.forecast(train, valid)
        n, expected, _, _ = self.forecast(train + valid, now)
        return {
            "available": True,
            "sample_sizes": sizes,
            "active_28d": n,
            "expected_inactive": round(expected, 1),
            "inactivity_pct": pct(expected, n),
            "brier": score,
            "baseline_brier": baseline,
        }


def segments(features, priced):
    """Deterministic 3-means of recency, active days and optionally spend, with farthest-first starts."""
    if len(features) < 30:
        return []
    freq = Counter(features)
    raw = sorted(freq)
    if len(raw) < 3:
        return []
    dim = 3 if priced else 2
    samples = [[math.log1p(v[k]) for k in range(dim)] for v in raw]
    n = len(features)
    columns = list(zip(*samples))
    scales = []
    for col in columns:
        mu = sum(y * freq[x] for x, y in zip(raw, col)) / n
        scales.append(math.sqrt(sum((y - mu) ** 2 * freq[x] for x, y in zip(raw, col)) / n) or 1)
    points = [tuple(v / s for v, s in zip(row, scales)) for row in samples]

    def dist(a, b):
        return sum((x - y) ** 2 for x, y in zip(a, b))

    centers = [points[0]]
    for _ in range(2):
        centers.append(max(points, key=lambda p: min(dist(p, c) for c in centers)))
    labels = []
    for _ in range(40):
        next_labels = [min(range(3), key=lambda i: dist(p, centers[i])) for p in points]
        if next_labels == labels:
            break
        labels = next_labels
        for i in range(3):
            pairs = [(p, freq[x]) for x, p, k in zip(raw, points, labels) if k == i]
            size = sum(w for _, w in pairs)
            if not size:
                return []
            centers[i] = tuple(sum(p[j] * w for p, w in pairs) / size for j in range(dim))
    rows = []
    for i in range(3):
        group = [x for x, k in zip(raw, labels) if k == i]
        count = sum(freq[x] for x in group)

        def avg(j, group=group, count=count):
            return sum(x[j] * freq[x] for x in group) / count

        rows.append(
            {
                "players": count,
                "recency_days": round(avg(0), 2),
                "active_days": round(avg(1), 2),
                "spend": round(avg(2) / 100, 2) if priced else None,
            }
        )
    return sorted(rows, key=lambda r: (r["recency_days"], -r["active_days"]))


class ValueCurve:
    """Observed gross spend per signup. Estimate the 30-day value from first-week spending."""

    def __init__(self):
        self.counts = Counter()

    def add(self, age, payments):
        for horizon in (1, 7, 30):
            if age >= horizon - 1:
                self.counts[horizon, "n"] += 1
                self.counts[horizon, "sum"] += sum(v for d, v in payments if 0 <= d < horizon)
        if age >= 6:
            stage = "mature" if age >= 29 else "recent"
            self.counts[stage, "n"] += 1
            self.counts[stage, "first"] += sum(v for d, v in payments if 0 <= d < 7)

    def result(self, priced):
        c = self.counts
        rows = [
            {
                "days": h,
                "eligible": c[h, "n"],
                "gross_per_signup": fraction(c[h, "sum"], 100 * c[h, "n"]) if priced else None,
            }
            for h in (1, 7, 30)
        ]
        forecast = None
        if (
            priced
            and c["mature", "n"] >= 30
            and c["recent", "n"] >= 30
            and c["mature", "first"] > 0
        ):
            multiplier = c[30, "sum"] / c["mature", "first"]
            forecast = {
                "eligible": c["recent", "n"],
                "multiplier": round(multiplier, 4),
                "gross_per_signup_30d": round(
                    multiplier * c["recent", "first"] / (100 * c["recent", "n"]), 4
                ),
            }
        return {"observed": rows, "estimate": forecast}
