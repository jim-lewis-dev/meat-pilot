"""Data-defined fitness grading, historical replay and point attribution."""

from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from itertools import groupby
import math
import re


GROUPS = (
    "Conditioning and recovery", "Muscular strength", "Muscular endurance",
    "Explosive power", "Speed and change of direction", "Mobility and flexibility",
    "Balance and coordination"
)
LEGACY_GROUPS = (
    "Cardio", "Speed and power", "Strength", "Grip", "Core and leg endurance",
    "Mobility", "Balance and coordination"
)


def normalize_timestamp(value):
    """Local civil time to seconds. A date alone means midnight."""
    if isinstance(value, datetime):
        if value.tzinfo is not None or value.microsecond:
            raise ValueError("Use local time to whole seconds.")
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat() + " 00:00:00"
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}([ T][0-9]{2}:[0-9]{2}(:[0-9]{2})?)?", text):
            try:
                return datetime.fromisoformat(text).isoformat(sep=" ", timespec="seconds")
            except ValueError:
                pass
    raise ValueError("Enter YYYY-MM-DD HH:MM[:SS] or a date alone for midnight.")


def _number(value, field):
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number.")
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{field} must be a finite number.") from None
    if not math.isfinite(result):
        raise ValueError(f"{field} must be a finite number.")
    return result


def _text(mapping, key):
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"A nonempty {key} is required.")
    return value


def _metric_id(value):
    if type(value) is not int or value < 1:
        raise ValueError("Test IDs must be positive integers.")
    return value


def parse_value(metric, value):
    """Return seconds for durations, a numeric result, 'U' or None."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
        if value.upper() == "U":
            return "U"
        if metric["kind"] == "duration" and ":" in value:
            parts = value.split(":")
            if (len(parts) not in (2, 3) or not all(re.fullmatch(r"[0-9]+", p) for p in parts[:-1])
                    or not re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]+)?", parts[-1])):
                raise ValueError("Enter mm:ss, h:mm:ss or elapsed seconds.")
            seconds = _number(parts[-1], "Seconds")
            minutes = _number(parts[-2], "Minutes")
            if seconds >= 60 or (len(parts) == 3 and minutes >= 60):
                raise ValueError("In h:mm:ss minutes and seconds must each be below 60.")
            hours = _number(parts[0], "Hours") if len(parts) == 3 else 0
            value = hours * 3600 + minutes * 60 + seconds
    number = _number(value, metric["name"])
    kind = metric["kind"]
    if kind in ("duration", "positive") and number <= 0:
        raise ValueError(f"{metric['name']} requires a positive result, or U for unable.")
    if kind in ("number", "count") and number < 0:
        raise ValueError(f"{metric['name']} requires a nonnegative result.")
    if kind == "count" and not number.is_integer():
        raise ValueError(f"{metric['name']} requires a whole number.")
    return number


def format_value(metric, value):
    if value is None:
        return ""
    if value == "U":
        return "U"
    if metric["kind"] == "duration":
        raw = Decimal(str(value))
        minutes = int(raw // 60)
        seconds = format(raw - 60 * minutes, "f")
        if "." in seconds:
            seconds = seconds.rstrip("0").rstrip(".")
        whole, point, frac = seconds.partition(".")
        return f"{minutes}:{whole.zfill(2)}{point}{frac}"
    return format(float(value), ".12g")


def validate_catalog(catalog):
    if not isinstance(catalog, list) or not catalog:
        raise ValueError("The catalog must contain tests.")
    ids, names = set(), set()
    for metric in catalog:
        if not isinstance(metric, dict):
            raise ValueError("A catalog test must be an object.")
        metric_id = _metric_id(metric.get("id"))
        name = _text(metric, "name")
        for key in ("unit", "protocol", "event"):
            _text(metric, key)
        if not isinstance(metric.get("side"), str):
            raise ValueError(f"{name} requires a side label or an empty string.")
        if metric_id in ids or name in names:
            raise ValueError(f"Duplicate catalog ID or name for {name}.")
        if metric.get("direction") not in ("higher", "lower"):
            raise ValueError(f"Invalid record direction for {name}.")
        if metric.get("kind") not in ("duration", "positive", "number", "count", "signed"):
            raise ValueError(f"Unknown measurement type for {name}.")
        ids.add(metric_id)
        names.add(name)
    return catalog


def _x(transform, raw):
    if transform == "speed":
        if raw is None:
            return 0.0
        if raw <= 0 or not math.isfinite(1 / raw):
            raise ValueError("Speed curves require positive, invertible times.")
        return 1 / raw
    return -raw if transform == "negate" else raw


def _positive(value, field):
    number = _number(value, field)
    if number <= 0:
        raise ValueError(f"{field} must be positive.")
    return number


def _setting(value, field):
    if type(value) not in (int, float):
        raise ValueError(f"{field} must be numeric in the model definition.")
    return _number(value, field)


def _positive_setting(value, field):
    return _positive(_setting(value, field), field)


def validate_version(catalog, version):
    validate_catalog(catalog)
    if not isinstance(version, dict):
        raise ValueError("A scoring version must be an object.")
    _text(version, "id")
    _text(version, "name")
    if version.get("missing") not in ("incomplete", "zero"):
        raise ValueError("Choose zero or incomplete for missing data.")
    if not 0.5 <= _setting(version.get("side_low_weight"), "Weaker-side weight") <= 1:
        raise ValueError("Weaker-side weight must be between 0.5 and 1.")
    _positive_setting(version.get("body_power"), "Body exponent")
    groups, events = version.get("groups"), version.get("events")
    if not isinstance(groups, list) or not isinstance(events, list) or not events:
        raise ValueError("Define category and event lists for this version.")
    seen_groups = set()
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("A category must have a name, weight and exponent.")
        name = _text(group, "name")
        if name in seen_groups:
            raise ValueError(f"Duplicate category {name}.")
        _positive_setting(group.get("weight"), "Category weight")
        _positive_setting(group.get("power"), "Category exponent")
        seen_groups.add(name)
    expected_groups = LEGACY_GROUPS if version["id"] == "1.1" else GROUPS
    if seen_groups != set(expected_groups):
        raise ValueError("Use the seven permanent category names. Only the original 1.1 model uses the historical categories.")
    catalog_by_id = {m["id"]: m for m in catalog}
    used_ids, event_names, used_groups = set(), set(), set()
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("An event must be an object.")
        name = _text(event, "name")
        if name in event_names:
            raise ValueError(f"Duplicate event name: {name}.")
        event_names.add(name)
        group = event.get("group")
        if group not in seen_groups:
            raise ValueError(f"{name} refers to an unknown category.")
        used_groups.add(group)
        ids = event.get("ids")
        if not isinstance(ids, list) or len(ids) not in (1, 2):
            raise ValueError(f"{name} must reference one test or a left/right pair.")
        for metric_id in ids:
            _metric_id(metric_id)
            if metric_id in used_ids or metric_id not in catalog_by_id:
                raise ValueError(f"{name} references a duplicate or unknown test ID {metric_id}.")
            used_ids.add(metric_id)
        if len(ids) == 2 and len({(catalog_by_id[i]["kind"], catalog_by_id[i]["unit"]) for i in ids}) != 1:
            raise ValueError(f"Both sides of {name} must have matching units and input types.")
        _positive_setting(event.get("weight"), "Event weight")
        transform = event.get("transform")
        if transform not in ("identity", "negate", "speed") or event.get("tail") not in ("log", "cap"):
            raise ValueError(f"Unsupported curve or tail in {name}.")
        knots = event.get("knots")
        if not isinstance(knots, list) or len(knots) < 2:
            raise ValueError(f"{name} needs at least two curve points.")
        prior_x, prior_y = -math.inf, 0
        previous_y = None
        for i, knot in enumerate(knots):
            if not isinstance(knot, (list, tuple)) or len(knot) != 2:
                raise ValueError(f"{name} needs (raw value, grade) curve points.")
            raw, grade = knot
            if raw is None and (transform != "speed" or i != 0):
                raise ValueError(f"Only a zero-speed floor may be null in {name}.")
            x = _x(transform, None if raw is None else _setting(raw, "Raw anchor"))
            y = _setting(grade, "Anchor grade")
            if x <= prior_x or y < prior_y or (i == 0 and y != 0):
                raise ValueError(f"{name} curve must begin at zero points and rise monotonically in performance order.")
            previous_y = prior_y
            prior_x, prior_y = x, y
        if event["tail"] == "log" and prior_y <= previous_y:
            raise ValueError(f"{name} needs a positive final slope for its logarithmic tail.")
        assist = event.get("assist")
        if assist is not None:
            if not isinstance(assist, dict) or len(ids) != 1 or catalog_by_id[ids[0]]["kind"] != "count":
                raise ValueError("An assisted-reps curve needs a single repetition test.")
            _positive_setting(assist.get("max_points"), "Assisted grade scale")
            _positive_setting(assist.get("exponent"), "Assisted grade exponent")
            if _grade_curve(event, 1) < assist["max_points"]:
                raise ValueError("Assisted credit must be below or equal to first-rep credit.")
    if used_groups != seen_groups:
        raise ValueError("Assign at least one scored event to each category.")
    return version


def _assistance(value, weight, assistance):
    if weight in (None, "") and assistance in (None, ""):
        return None, None
    if value != 0:
        raise ValueError("Assistance belongs to a zero strict-rep attempt.")
    weight = _positive(weight, "Body weight")
    assistance = _positive(assistance, "Six-rep assistance")
    if assistance > weight:
        raise ValueError("Assistance cannot exceed body weight.")
    return weight, assistance


def normalize_observation(catalog, record):
    """Validate a committed editable log row; same test and timestamp identify one entry."""
    if not isinstance(record, dict):
        raise ValueError("A log entry must be an object.")
    by_id = {metric["id"]: metric for metric in catalog}
    metric_id = _metric_id(record.get("id"))
    if metric_id not in by_id:
        raise ValueError(f"Unknown test ID {metric_id}.")
    metric = by_id[metric_id]
    value = parse_value(metric, record.get("value"))
    if value is None:
        raise ValueError("Enter a result or U for unable.")
    bw, assistance = _assistance(value, record.get("body_weight"), record.get("assistance"))
    if bw is not None and metric["kind"] != "count":
        raise ValueError("Assistance fields require a repetition test.")
    notes = record.get("notes", "")
    if notes is None:
        notes = ""
    if not isinstance(notes, str):
        raise ValueError("Notes must contain text.")
    return dict(timestamp=normalize_timestamp(record.get("timestamp")), id=metric_id, value=value,
                body_weight=bw, assistance=assistance, notes=notes)


def _grade_curve(event, raw, weight=None, assist=None, knots=None):
    if raw == "U":
        return 0.0
    if raw == 0 and assist is not None and event.get("assist") is not None:
        rule = event["assist"]
        return rule["max_points"] * (1 - assist / weight) ** rule["exponent"]
    knots = knots or [(_x(event["transform"], a), b) for a, b in event["knots"]]
    x = _x(event["transform"], raw)
    if x <= knots[0][0]:
        return 0.0
    i = bisect_left(knots, (x, -math.inf))
    if i < len(knots):
        x0, y0 = knots[i - 1]
        x1, y1 = knots[i]
        return y0 + (y1 - y0) * ((x - x0) / (x1 - x0))
    lo, previous = knots[-2]
    last, top = knots[-1]
    if event["tail"] == "cap":
        return top
    width, gain = last - lo, x - last
    ratio = gain / width
    increment = math.log1p(ratio) if math.isfinite(ratio) else math.log(gain) - math.log(width)
    return top + (top - previous) * increment


class _Scorer:
    def __init__(self, catalog, version):
        self.catalog = {m["id"]: m for m in catalog}
        self.version = version
        self.events = version["events"]
        self.by_metric = {mid: ev for ev in self.events for mid in ev["ids"]}
        self.knots = {ev["name"]: [(_x(ev["transform"], a), b) for a, b in ev["knots"]] for ev in self.events}
        self.members = {g["name"]: [e for e in self.events if e["group"] == g["name"]] for g in version["groups"]}
        self.missing = 0.0 if version["missing"] == "zero" else None

    def grade(self, record):
        event = self.by_metric.get(record["id"])
        if event is None:
            return None
        return _grade_curve(event, record["value"], record.get("body_weight"), record.get("assistance"),
                            self.knots[event["name"]])

    def aggregate(self, grades):
        low_weight = self.version["side_low_weight"]
        events, groups = {}, {}
        for event in self.events:
            ids = event["ids"]
            a, b = [grades.get(mid, self.missing) for mid in (ids[0], ids[-1])]
            combined = None
            if a is not None and b is not None:
                combined = a if a == b else min(a,b) * low_weight + max(a,b) * (1 - low_weight)
            events[event["name"]] = dict(left=a,right=b,combined=combined,group=event["group"],weight=event["weight"])
        totals = {}
        for group in self.version["groups"]:
            name = group["name"]
            members = self.members[name]
            ids = [i for m in members for i in m["ids"]]
            result = dict(weight=group["weight"], count=sum(i in grades for i in ids), total=len(ids))
            for ax in ("combined", "left", "right"):
                result[ax] = _power_mean([(m["weight"],events[m["name"]][ax]) for m in members], group["power"])
            groups[name] = result
        for axis in ("combined","left","right"):
            totals[axis] = _power_mean([(g["weight"],g[axis]) for g in groups.values()], self.version["body_power"])
        return dict(overall=totals["combined"],left=totals["left"],right=totals["right"],events=events,groups=groups)


def _power_mean(values, exponent):
    if any(val is None for _, val in values):
        return None
    maximum = max(val for _, val in values)
    if maximum == 0 or all(val == maximum for _, val in values):
        return maximum
    weight_sum = math.fsum(w for w, _ in values)
    normalized = math.fsum((w / weight_sum) * (v / maximum) ** exponent for w,v in values)
    return maximum * normalized ** (1 / exponent)


def grader(catalog, version):
    """Compile one model for efficient grading of previously validated log rows."""
    return _Scorer(catalog, version).grade


def score(catalog, version, metric_id, value, body_weight=None, assistance=None):
    scorer = _Scorer(catalog, version)
    if metric_id not in scorer.catalog:
        raise ValueError("Unknown test ID.")
    raw = parse_value(scorer.catalog[metric_id], value)
    if raw is None:
        return scorer.missing if metric_id in scorer.by_metric else None
    bw, assist = _assistance(raw,body_weight,assistance)
    return scorer.grade(dict(id=metric_id,value=raw,body_weight=bw,assistance=assist))


def _as_of(value):
    return normalize_timestamp(value if value is not None else datetime.now().replace(microsecond=0))


def snapshot(catalog, version, observations, as_of=None):
    cutoff = _as_of(as_of)
    scorer = _Scorer(catalog,version)
    latest, best = {}, {}
    for r in observations:
        mid = r["id"]
        if r["timestamp"] <= cutoff and (mid not in latest or r["timestamp"] > latest[mid]["timestamp"]):
            latest[mid] = r
        prev = best.get(mid)
        if prev is None or _is_record(scorer.catalog[mid], r, prev):
            best[mid] = r
    return _snapshot_result(scorer, latest, best, cutoff)


def _is_record(metric, row, previous):
    raw, current = row["value"], previous["value"]
    if raw == current:
        return row["timestamp"] < previous["timestamp"]
    if raw == "U":
        return False
    if current == "U":
        return True
    return raw < current if metric["direction"] == "lower" else raw > current


def _snapshot_result(scorer, latest, best, cutoff):
    def graded(record):
        return dict(record, grade=scorer.grade(record)) if record else None
    metrics, grades = {}, {}
    for mid in scorer.catalog:
        cur = graded(latest.get(mid))
        used = mid in scorer.by_metric
        grade = cur["grade"] if cur else (scorer.missing if used else None)
        metrics[mid] = dict(current=cur,best=graded(best.get(mid)),grade=grade,active=used)
        if used and cur:
            grades[mid] = grade
    measured_dates = [latest[mid]["timestamp"] for mid in grades]
    return dict(**scorer.aggregate(grades), metrics=metrics, count=len(grades), total=len(scorer.by_metric),
                as_of=cutoff, oldest=min(measured_dates,default=None))


def timeline(catalog, version, observations, as_of=None):
    cutoff = _as_of(as_of)
    scorer = _Scorer(catalog,version)
    grades, history = {}, []
    eligible = sorted((r for r in observations if r["timestamp"] <= cutoff and r["id"] in scorer.by_metric),
                      key=lambda r: r["timestamp"])
    for when, rows in groupby(eligible,key=lambda r:r["timestamp"]):
        grades.update((r["id"],scorer.grade(r)) for r in rows)
        result = scorer.aggregate(grades)
        history.append(dict(timestamp=when,overall=result["overall"],left=result["left"],right=result["right"],
                            groups={g:v["combined"] for g,v in result["groups"].items()},count=len(grades)))
    return history


def attribution(catalog, version, observations, start, end):
    """Reconcile per-test changes. Average forward and reverse orders within each timestamp."""
    start, end = normalize_timestamp(start), normalize_timestamp(end)
    if start > end:
        raise ValueError("The comparison start must precede the end.")
    scorer = _Scorer(catalog, version)
    sorted_obs = sorted((r for r in observations if r["timestamp"] <= end and r["id"] in scorer.by_metric),
                        key=lambda r:(r["timestamp"], r["id"]))
    initial = {r["id"]:scorer.grade(r) for r in sorted_obs if r["timestamp"] <= start}
    grades = initial.copy()
    def body(g):
        return scorer.aggregate(g)["overall"]
    before = body(grades)
    details = {}
    for _, grouped in groupby((r for r in sorted_obs if r["timestamp"] > start), key=lambda r:r["timestamp"]):
        batch = list(grouped)
        updates = {r["id"]:scorer.grade(r) for r in batch}
        deltas = defaultdict(float)
        if before is not None:
            for path in (batch, reversed(batch)):
                partial = grades.copy()
                prior_total = body(partial)
                for r in path:
                    mid = r["id"]
                    partial[mid] = updates[mid]
                    new_total = body(partial)
                    deltas[mid] += (new_total - prior_total) / 2
                    prior_total = new_total
        for r in batch:
            mid = r["id"]
            kind = "Performance" if mid in grades else "First measurement"
            key = mid,kind
            if key not in details:
                details[key] = dict(id=mid,name=scorer.catalog[mid]["name"],group=scorer.by_metric[mid]["group"],
                                    delta=0.0 if before is not None else None,kind=kind,before=grades.get(mid,scorer.missing),
                                    after=updates[mid])
            if before is not None:
                details[key]["delta"] += deltas[mid]
            details[key]["after"] = updates[mid]
        grades.update(updates)
    after = body(grades)
    delta = after - before if before is not None and after is not None else None
    rows = sorted(details.values(), key=lambda r: (-abs(r["delta"] or 0),r["id"],r["kind"]))
    return dict(before=before,after=after,delta=delta,rows=rows)


def allocations_at_precision(rows, delta, places=2):
    """Displayed contributions sum to the displayed net, including negative intervals."""
    if delta is None:
        return [None for _ in rows]
    factor = 10 ** places
    exact = [(r["delta"] or 0.0) * factor for r in rows]
    rounded = [math.floor(v) for v in exact]
    remaining = round(delta * factor) - sum(rounded)
    for i in sorted(range(len(rows)),key=lambda i:exact[i]-rounded[i], reverse=True)[:remaining]:
        rounded[i] += 1
    return [n / factor for n in rounded]


def _first_numeric_target(metric, event):
    """Select the earliest feasible positive-grade benchmark as an explicit scenario."""
    for raw, grade in event["knots"]:
        if raw is None or grade <= 0:
            continue
        if metric["kind"] == "count":
            raw = math.ceil(raw) if metric["direction"] == "higher" else math.floor(raw)
        try:
            return parse_value(metric, raw)
        except ValueError:
            continue
    return None


def sensitivity(catalog, version, observations, as_of=None, targets=None, assist_targets=None):
    """Project each test independently, holding every other current result fixed.

    Default to one measured unit better (one second for race durations). For an
    absent or unable result, show the first attainable benchmark as an absolute
    target. `targets` maps test IDs to explicit numeric results in native units
    or elapsed-time text. `assist_targets` instead varies the assistance in lb
    of an existing zero-strict six-rep observation at fixed body weight. Returned
    deltas are finite differences in points.
    """
    targets = {} if targets is None else targets
    if not isinstance(targets, dict):
        raise ValueError("Targets must map each selected test ID to its absolute result.")
    assist_targets = {} if assist_targets is None else assist_targets
    if not isinstance(assist_targets, dict):
        raise ValueError("Assistance targets must map test IDs to six-rep assistance in pounds.")
    if set(targets).intersection(assist_targets):
        raise ValueError("Choose a strict-rep target or an assistance target for each test.")
    scorer = _Scorer(catalog, version)
    for mid in (*targets, *assist_targets):
        if _metric_id(mid) not in scorer.by_metric:
            raise ValueError(f"Test {mid} is outside the selected model.")
    cutoff = _as_of(as_of)
    current = {}
    for record in observations:
        mid, stamp = record["id"], record["timestamp"]
        if mid in scorer.by_metric and stamp <= cutoff and (mid not in current or stamp > current[mid]["timestamp"]):
            current[mid] = record
    grades = {mid: scorer.grade(record) for mid, record in current.items()}
    initial = scorer.aggregate(grades)

    def difference(before, after):
        return None if before is None or after is None else after - before

    rows = []
    for mid, event in scorer.by_metric.items():
        metric, record = scorer.catalog[mid], current.get(mid)
        raw = record["value"] if record else None
        measured = raw not in (None, "U")
        current_assist = record.get("assistance") if record else None
        weight = record.get("body_weight") if record else None
        target_assist = None
        if mid in assist_targets:
            if raw != 0 or not event.get("assist") or current_assist is None or weight is None:
                raise ValueError(f"{metric['name']} needs a zero-rep result with six-rep assistance and body weight.")
            _, target_assist = _assistance(0, weight, assist_targets[mid])
            target = 0.0
        elif mid in targets:
            target = parse_value(metric, targets[mid])
            if target in (None, "U"):
                raise ValueError(f"Enter a numeric target for {metric['name']}.")
        elif measured:
            proposed = raw + (1 if metric["direction"] == "higher" else -1)
            try:
                target = parse_value(metric, proposed)
            except ValueError:
                target = None
        else:
            target = _first_numeric_target(metric, event)
        kind = ("First measurement" if raw is None else "First numeric result" if raw == "U" else
                "Target" if mid in targets else "Improvement")
        if mid in assist_targets:
            kind = "Assistance target"
        elif target is None:
            kind = "Unit unavailable" if measured else "Target needed"
        before = grades.get(mid, scorer.missing)
        group, ev_name = event["group"], event["name"]
        category_before = initial["groups"][group]["combined"]
        pair_before = initial["events"][ev_name]["combined"]
        after, projected = None, None
        if target is not None:
            # Retain six-rep assistance only when staying at the current zero strict result.
            candidate = dict(record) if measured and raw == target else {"id": mid}
            candidate["value"] = target
            if target_assist is not None:
                candidate.update(assistance=target_assist, body_weight=weight)
            after = scorer.grade(candidate)
            projected = scorer.aggregate({**grades, mid: after})
        body_after = projected["overall"] if projected else None
        category_after = projected["groups"][group]["combined"] if projected else None
        pair_after = projected["events"][ev_name]["combined"] if projected else None
        rows.append(dict(id=mid, name=metric["name"], group=group, unit=metric["unit"], current=raw,
                         target=target, step=target - raw if measured and target is not None else None,
                         kind=kind, body_weight=weight, assistance_before=current_assist,
                         assistance_after=(target_assist if mid in assist_targets else
                                           current_assist if measured and raw == target else None),
                         before=before, after=after, test_delta=difference(before, after),
                         paired_before=pair_before, paired_after=pair_after,
                         paired_delta=difference(pair_before, pair_after),
                         category_before=category_before, category_after=category_after,
                         category_delta=difference(category_before, category_after), body_before=initial["overall"],
                         body_after=body_after, body_delta=difference(initial["overall"], body_after)))
    return sorted(rows, key=lambda row: (row["body_delta"] is None, -(row["body_delta"] or 0), row["id"]))
