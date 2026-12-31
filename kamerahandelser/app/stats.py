"""Räknar djurbesök per art, timme och dag."""
from collections import defaultdict
from datetime import datetime, timedelta

# Högst så lång tid mellan två händelser i samma besök. Något mer än automationens
# väntetid på 10 minuter, annars delas ett djur som stannar kvar upp i flera besök.
GAP = 15 * 60
UNKNOWN = "okänt djur"
WINDOW = 3        # timmar i "oftast"
ENOUGH = 5        # färre besök än så säger inget om dygnsrytmen


def visits(rows, gap=GAP):
    """[(art, starttid, sista händelsens tid)] ur rader med ts, camera och species."""
    found, latest = [], {}
    for r in sorted(rows, key=lambda r: r["ts"]):
        names = {s.strip().casefold() for s in (r["species"] or "").split(",")} - {""}
        for name in sorted(names or {UNKNOWN}):
            key = name, r["camera"]
            visit = latest.get(key)
            if visit and r["ts"] - visit[2] <= gap:
                visit[2] = r["ts"]
            else:
                latest[key] = visit = [name, r["ts"], r["ts"]]
                found.append(visit)
    return [tuple(v) for v in found]


def peak(hours):
    """Första timmen i de tre timmar då minst hälften av besöken börjar, annars None."""
    total = sum(hours)
    sums = [sum(hours[(h + n) % 24] for n in range(WINDOW)) for h in range(24)]
    best = max(sums)
    return sums.index(best) if total >= ENOUGH and best * 2 >= total else None


def summary(rows, first, last):
    """Besök som började från och med dagen first till och med last."""
    hours, latest = defaultdict(lambda: [0] * 24), {}
    days = {(first + timedelta(n)).isoformat(): 0 for n in range((last - first).days + 1)}
    for name, start, end in visits(rows):
        t = datetime.fromtimestamp(start)
        day = t.date().isoformat()
        if day not in days:
            continue
        days[day] += 1
        hours[name][t.hour] += 1
        latest[name] = max(end, latest.get(name, 0))
    species = [{"name": name, "visits": sum(h), "hours": h, "peak": peak(h),
                "last": datetime.fromtimestamp(latest[name]).strftime("%Y-%m-%d %H:%M"),
                "known": name != UNKNOWN} for name, h in hours.items()]
    species.sort(key=lambda s: (-s["visits"], s["name"]))
    return {"species": species, "days": [{"day": d, "visits": n} for d, n in days.items()]}
