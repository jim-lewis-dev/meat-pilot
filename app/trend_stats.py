"""Statistics for timestamped fitness measurements on desktop and mobile."""

from statistics import fmean, variance


def describe(values, lower_is_better=False):
    """Statistics over actual observations, retaining failed attempts as breaks in improvement streaks."""
    numeric = [float(v) for v in values if v is not None]
    if not numeric:
        return None
    streak = longest = 0
    previous = None
    for point in values:
        if point is None or previous is None:
            streak = 0
        else:
            improved = point < previous if lower_is_better else point > previous
            streak = streak + 1 if improved else 0
        longest = max(streak, longest)
        previous = point
    best = min(numeric) if lower_is_better else max(numeric)
    return {
        "count": len(numeric), "mean": fmean(numeric),
        "variance": variance(numeric) if len(numeric) > 1 else None,
        "min": min(numeric), "max": max(numeric), "best": best,
        "change": numeric[-1] - numeric[0] if len(numeric) > 1 else None,
        "off_best": abs(best - numeric[-1]), "streak": streak, "longest": longest
    }
