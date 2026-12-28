"""
Boxing: upcoming fights, forecasts, odds and results. Data: Boxerbook (boxerbook.com).

python boxing.py    update everything once (GitHub runs this twice a day)
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

import pandas as pd

import store
from store import Trouble

FIGHT_COLS = ["fight_id", "starts_at", "date", "a", "b", "record_a", "record_b", "id_a", "id_b", "division", "rounds", "title", "place", "url",
              "forecast", "market", "first_market", "books", "you", "why", "winner", "method", "source"]
FIGHT_NUMBERS = ["rounds", "forecast", "market", "first_market", "books", "you"]
BET_COLS = ["placed_at", "date", "fight_id", "fight", "pick", "odds", "stake", "status", "profit"]
BET_NUMBERS = ["odds", "stake", "profit"]
WEIGHTS = {"min": "Minimumweight", "lfly": "Light flyweight", "fly": "Flyweight", "sfly": "Super flyweight", "ban": "Bantamweight",
           "sban": "Super bantamweight", "fea": "Featherweight", "sfea": "Super featherweight", "lig": "Lightweight", "slig": "Super lightweight",
           "wel": "Welterweight", "swel": "Super welterweight", "mid": "Middleweight", "smid": "Super middleweight", "lhea": "Light heavyweight",
           "cru": "Cruiserweight", "bri": "Bridgerweight", "hea": "Heavyweight"}


def fights():
    return store.read("fights.csv", FIGHT_COLS, FIGHT_NUMBERS)


def bets():
    return store.read("bets.csv", BET_COLS, BET_NUMBERS)


def boxers():
    target = os.path.join(store.STATE, "boxers.json")
    if not os.path.exists(target):
        return {}
    with open(target, encoding="utf-8") as f:
        return json.load(f)


def weight(code):
    if not isinstance(code, str):
        return ""
    women = code.startswith("w_")
    name = WEIGHTS.get(code[2:] if women else code, "")
    return f"Women's {name.lower()}" if women and name else name


def implied(american):
    return -american / (-american + 100) if american < 0 else 100 / (american + 100)


def profit(status, odds, stake):
    if status != "Won":
        return -stake if status == "Lost" else 0.0
    return round(stake * (odds / 100 if odds > 0 else 100 / -odds), 2)


def started(x):
    return datetime.fromisoformat(x["starts_at"]) <= datetime.now(timezone.utc)


# ---------- Boxerbook ----------
def ask(where, key=""):
    headers = {"User-Agent": "boxing-personal/1.0 (one person's picks)", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        with urllib.request.urlopen(urllib.request.Request("https://boxerbook.com/v1/" + where, headers=headers), timeout=30) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as e:
        raise Trouble({401: "Boxerbook didn't accept the key.", 403: "Boxerbook didn't accept the key.",
                       429: "Boxerbook's daily limit is used up. It will try again next run."}.get(
                           e.code, f"Boxerbook returned error {e.code}.")) from None
    except (OSError, ValueError):
        raise Trouble("Couldn't reach Boxerbook.") from None


def row_for(x, event):
    turned = x.get("display") == ["b", "a"]   # Boxerbook says which name goes first
    side = lambda s, k: (x[{"a": "b", "b": "a"}[s] if turned else s] or {}).get(k)
    chance = lambda p: None if p is None else round(1 - p, 4) if turned else p
    start = x.get("start_utc")
    # With no start time, lock early on fight day so nothing can be changed after the bell
    start = datetime.fromisoformat(start.replace("Z", "+00:00")) if start else datetime.fromisoformat(x["date"] + "T08:00:00+00:00")
    text = lambda v: None if v is None else str(v)
    market = x.get("market") or {}
    return {"fight_id": str(x["id"]), "starts_at": start.isoformat(), "date": x["date"], "a": side("a", "name"), "b": side("b", "name"),
            "record_a": side("a", "record"), "record_b": side("b", "record"), "id_a": text(side("a", "id")), "id_b": text(side("b", "id")),
            "division": x.get("division"), "rounds": x.get("scheduled_rounds"), "title": x.get("title_text"),
            "place": ", ".join(v for v in (event.get("venue"), event.get("city"), event.get("country")) if v) or None, "url": x.get("url"),
            "forecast": chance((x.get("forecast") or {}).get("p_a")), "market": chance(market.get("p_a")), "books": market.get("books")}


def save_schedule(d, schedule):
    """Add new fights and refresh unstarted ones. Started fights are locked."""
    lines = []
    for event in schedule["events"]:
        for x in event["bouts"]:
            row = row_for(x, event)
            if x.get("status") not in (None, "scheduled") or not row["a"] or not row["b"] or started(row):
                continue
            have = d.index[d["fight_id"] == row["fight_id"]]
            if not len(have):
                d = store.add(d, {**row, "first_market": row["market"], "source": "auto"}, FIGHT_NUMBERS)
                lines.append(f"New fight: {row['a']} vs {row['b']}, {row['date']}")
                continue
            i = have[0]
            if {row["a"], row["b"]} != {d.loc[i, "a"], d.loc[i, "b"]}:   # a replacement opponent: start over
                lines.append(f"Changed: {d.loc[i, 'a']} vs {d.loc[i, 'b']} is now {row['a']} vs {row['b']}. Your percentage was cleared.")
                row |= {"first_market": row["market"], "you": None, "why": None}
            elif row["a"] != d.loc[i, "a"]:   # same two, listed the other way round
                row |= {"you": None if pd.isna(d.loc[i, "you"]) else 1 - d.loc[i, "you"],
                        "first_market": None if pd.isna(d.loc[i, "first_market"]) else 1 - d.loc[i, "first_market"]}
            elif pd.isna(d.loc[i, "first_market"]):
                row["first_market"] = row["market"]
            for c, v in row.items():
                if v is None and c in ("market", "books", "forecast") and pd.notna(d.loc[i, c]) and "you" not in row:
                    continue   # keep the last known number
                d.loc[i, c] = v
    return d, lines


def grade(d, results):
    lines, by_id = [], {str(x["id"]): x for x in results["bouts"]}
    for i, x in d[d["winner"].isna()].iterrows():
        r = by_id.get(x["fight_id"])
        if not r or r.get("winner") not in ("a", "b", "draw", "nc"):
            continue
        won = {"draw": "Draw", "nc": "No contest"}.get(r["winner"]) or (r[r["winner"]] or {}).get("name")
        if won not in (x["a"], x["b"], "Draw", "No contest"):
            continue
        how = " ".join(str(v) for v in (r.get("method"), f"in round {r['round']}" if r.get("round") and r.get("method") not in ("UD", "SD", "MD", "PTS") else None) if v)
        d.loc[i, ["winner", "method"]] = [won, how or None]
        lines.append(f"Result: {x['a']} vs {x['b']}: {won}{'' if won in ('Draw', 'No contest') else ' won'}{', ' + how if how else ''}")
    return lines


def settle(b, i, status):
    b.loc[i, "status"] = status
    b.loc[i, "profit"] = profit(status, b.loc[i, "odds"], b.loc[i, "stake"])


def settle_bets(b, d):
    done, lines = d[d["winner"].notna()].set_index("fight_id")["winner"], []
    for i, x in b[b["status"] == "Open"].iterrows():
        if x["fight_id"] in done.index:
            won = done[x["fight_id"]]
            settle(b, i, "Refunded" if won in ("Draw", "No contest") else "Won" if won == x["pick"] else "Lost")
            lines.append(f"Bet {b.loc[i, 'status'].lower()}: {x['pick']} ({b.loc[i, 'profit']:+.2f})")
    return lines


def fetch_boxers(d, key, most=40):
    """Height, reach, age and stance for boxers in upcoming fights. Needs the free key."""
    known, new = boxers(), 0
    fresh = str(date.today() - timedelta(days=21))
    for _, x in d[d["winner"].isna()].sort_values("starts_at").iterrows():
        for who in (x["id_a"], x["id_b"]):
            if pd.isna(who) or known.get(who, {}).get("seen", "") > fresh or new >= most or started(x):
                continue
            c = ask(f"boxers/{who}", key)
            c = c.get("boxer", c)
            known[who] = {**{k: c.get(k) for k in ("name", "birth_date", "height_cm", "reach_cm", "stance")}, "seen": str(date.today())}
            new += 1
            time.sleep(1.2)
    if new:
        store.write_text("boxers.json", json.dumps(known, indent=1, ensure_ascii=False))
    return new


def note(lines):
    target, old = os.path.join(store.STATE, "activity.txt"), []
    if os.path.exists(target):
        with open(target, encoding="utf-8") as f:
            old = f.readlines()[-300:]
    store.write_text("activity.txt", "".join(old + [f"{datetime.now():%Y-%m-%d %H:%M}  {x}\n" for x in lines]))


def update(key=""):
    d, b = fights(), bets()
    before, bets_before = d.to_csv(index=False), b.to_csv(index=False)
    lines = grade(d, ask("results?days=14", key))
    d, more = save_schedule(d, ask("schedule?when=30d", key))
    lines += more + settle_bets(b, d)
    if d.to_csv(index=False) != before:
        store.write("fights.csv", d)
    if b.to_csv(index=False) != bets_before:
        store.write("bets.csv", b)
    if key:
        try:
            fetch_boxers(d, key)
        except Trouble as e:
            lines.append(f"Boxer details: {e}")
    return lines


# ---------- Explaining ----------
def age(born, day):
    try:
        return (date.fromisoformat(day) - date.fromisoformat(str(born)[:10])).days / 365.25
    except ValueError:
        return None


def facts(x, cards):
    """Plain differences between the two, for judging a fight. These don't feed the forecast."""
    a, b = cards.get(x["id_a"], {}), cards.get(x["id_b"], {})
    out = []
    ages = age(a.get("birth_date"), x["date"]), age(b.get("birth_date"), x["date"])
    if None not in ages and abs(ages[0] - ages[1]) >= 3:
        out.append(f"{x['a'] if ages[0] < ages[1] else x['b']} is {abs(ages[0] - ages[1]):.0f} years younger")
    for k, word in (("reach_cm", "reach"), ("height_cm", "height")):
        if a.get(k) and b.get(k) and abs(a[k] - b[k]) >= 4:
            out.append(f"{x['a'] if a[k] > b[k] else x['b']} has a {abs(a[k] - b[k]) / 2.54:.0f} inch {word} advantage")
    left = [n for n, c in ((x["a"], a), (x["b"], b)) if str(c.get("stance")).lower() == "southpaw"]
    if len(left) == 1:
        out.append(f"{left[0]} is a southpaw")
    for n, r in ((x["a"], x["record_a"]), (x["b"], x["record_b"])):
        if isinstance(r, str) and r.count("-") >= 1:
            won, lost = (int(v) for v in r.split("-")[:2])
            if won + lost < 8:
                out.append(f"{n} has only {won + lost} pro fights")
            elif lost == 0:
                out.append(f"{n} is unbeaten in {won}")
    return out


def health(p, won):
    """Do favorites win as often as the numbers say?"""
    if len(p) < 50:
        return f"{len(p)} of 50 finished fights needed before this can be judged."
    fav, hit = p.where(p >= .5, 1 - p), won.where(p >= .5, 1 - won)
    z = (hit - fav).sum() / math.sqrt((fav * (1 - fav)).sum())
    says = f"Favorites should have won {fav.mean():.0%} of {len(p)} fights, and won {hit.mean():.0%}. "
    return says + ("That's within normal luck." if abs(z) <= 2 else "It's overconfident." if z < 0 else "It's too cautious.")


if __name__ == "__main__":
    try:
        found = update(os.environ.get("BOXERBOOK_KEY", "").strip())
    except Trouble as problem:
        note([f"Problem: {problem}"])
        sys.exit(str(problem))
    print("\n".join(found) or "Nothing new.")
    if found:
        note(found)
