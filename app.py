"""Boxing Picks. Run with:  python -m streamlit run boxing/app.py"""
import hmac
import os
import time
from datetime import datetime, timedelta, timezone

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Boxing Picks", page_icon="🥊", layout="centered")
try:
    secrets = dict(st.secrets)
except (FileNotFoundError, st.errors.StreamlitAPIException):
    secrets = {}
NEEDED = ["GITHUB_REPO", "GITHUB_TOKEN", "APP_PASSWORD"]
missing = [k for k in NEEDED if not str(secrets.get(k, "")).strip()]
if missing and not os.environ.get("BOXING_LOCAL"):   # never open half set up, or without a password
    st.title("Boxing Picks")
    st.error(f"Not set up yet. Missing from this app's Secrets: {', '.join(missing)}.")
    st.write("Open Manage app, then the menu, then Settings and Secrets. Each line looks like NAME = \"value\", with the quotes.")
    st.stop()
if not missing:
    os.environ["TZ"] = "PST8PDT,M3.2.0,M11.1.0"
    if hasattr(time, "tzset"):
        time.tzset()

import boxing  # noqa: E402
import store  # noqa: E402
from store import Trouble  # noqa: E402

if not missing:
    store.connect(str(secrets["GITHUB_REPO"]).strip(), str(secrets["GITHUB_TOKEN"]).strip(), "/tmp/boxing_state")

st.title("Boxing Picks")
if secrets.get("APP_PASSWORD") and not st.session_state.get("open"):
    with st.form("door"):
        typed = st.text_input("Password", type="password")
        if st.form_submit_button("Open", type="primary"):
            if hmac.compare_digest(typed.encode(), str(secrets["APP_PASSWORD"]).encode()):
                st.session_state.open = True
                st.rerun()
            time.sleep(2)
            st.error("That's not it.")
    st.stop()

try:
    store.pull()
except Trouble as e:
    st.error(f"Your saved fights didn't load. {e}")

DARK = getattr(st.context.theme, "type", None) == "dark"
BLUE, ORANGE, AQUA = ("#338ced", "#e76624", "#00a888") if DARK else ("#257de0", "#f47230", "#00b894")   # told apart by color-blind readers
MUTED = "#8c8c8c"
WHO = {"Forecast": ("forecast", BLUE), "You": ("you", ORANGE), "Betting odds": ("market", AQUA)}


def money(x):
    return f"{'-' if x < 0 else ''}${abs(x):,.2f}"


def american(p):
    p = min(max(p, .01), .99)
    return f"{-100 * p / (1 - p):.0f}" if p >= .5 else f"+{100 * (1 - p) / p:.0f}"


def save(name, d):
    try:
        store.write(name, d)
    except Trouble as e:
        st.error(str(e))
        st.stop()


def bet_form(x, key):
    c = st.columns(3)
    pick = c[0].selectbox("Pick", [x["a"], x["b"]], key=key + "pick")
    odds = c[1].number_input("Your odds", value=None, step=5, key=key + "odds", placeholder="-150")
    stake = c[2].number_input("Amount ($)", .01, value=None, step=5.0, key=key + "stake", placeholder="10")
    good = odds is not None and abs(odds) >= 100
    if good:
        parts = [f"{who.lower()} {x[c] if pick == x['a'] else 1 - x[c]:.0%}" for who, (c, _) in WHO.items() if pd.notna(x[c])]
        st.caption(f"At {odds:+d}, {pick} has to win {boxing.implied(odds):.0%} of the time to break even." + (f" Chances: {', '.join(parts)}." if parts else ""))
    if st.button("Log this bet", key=key + "log"):
        if not good or not stake:
            st.error("Enter American odds, such as -150 or +130, and an amount.")
        else:
            save("bets.csv", store.add(boxing.bets(), {"placed_at": f"{datetime.now():%Y-%m-%d %H:%M}", "date": x["date"], "fight_id": x["fight_id"],
                                                       "fight": f"{x['a']} vs {x['b']}", "pick": pick, "odds": odds, "stake": stake, "status": "Open"}, boxing.BET_NUMBERS))
            st.success("Logged. It's in the Bets tab.")


def card(x, cards):
    key, a, b = "f" + x["fight_id"], x["a"], x["b"]
    with st.container(border=True):
        bits = [boxing.weight(x["division"]), f"{x['rounds']:.0f} rounds" if pd.notna(x["rounds"]) else "", x["place"] if pd.notna(x["place"]) else ""]
        st.caption(" · ".join(v for v in bits if v))
        if pd.notna(x["title"]):
            st.write(f"**{x['title']}**")
        best = x["market"] if pd.notna(x["market"]) else x["forecast"]
        c = st.columns(2)
        for col, name, record, p in ((c[0], a, x["record_a"], best), (c[1], b, x["record_b"], 1 - best)):
            col.metric(name, "No forecast" if pd.isna(p) else f"{p:.0%}", record if pd.notna(record) else None, delta_color="off", delta_arrow="off")
        if pd.notna(best):
            st.progress(float(best))
            rows = [[who, f"{x[c]:.0%}", f"{1 - x[c]:.0%}", f"{american(x[c])} / {american(1 - x[c])}"] for who, (c, _) in WHO.items() if pd.notna(x[c])]
            st.dataframe(pd.DataFrame(rows, columns=["", a, b, "Fair odds"]), hide_index=True, width="stretch")
            if pd.notna(x["market"]) and pd.notna(x["first_market"]) and abs(x["market"] - x["first_market"]) >= .02:
                st.caption(f"The odds have moved {abs(x['market'] - x['first_market']):.0%} toward {a if x['market'] > x['first_market'] else b} since they were first saved.")
        known = boxing.facts(x, cards)
        if known:
            st.write("; ".join(known) + ".")
        with st.form(key + "mine"):
            c = st.columns([1, 2])
            you = c[0].number_input(f"Your % for {a}", 1, 99, value=None if pd.isna(x["you"]) else round(x["you"] * 100))
            why = c[1].text_input("Why?", value="" if pd.isna(x["why"]) else x["why"], placeholder="Better jab, but his chin worries me")
            if st.form_submit_button("Save my pick"):
                if you is None:
                    st.error("Enter your percentage first.")
                else:
                    d = boxing.fights()
                    i = d.index[d["fight_id"] == x["fight_id"]][0]
                    d.loc[i, "you"] = you / 100
                    d.loc[i, "why"] = why or None
                    save("fights.csv", d)
                    st.rerun()
        with st.expander("Log a bet"):
            bet_form(x, key)
        if pd.notna(x["url"]):
            st.caption(f"[Records and details on Boxerbook]({x['url']})")


def upcoming(d, cards):
    d = d[d["winner"].isna()]
    d = d[[not boxing.started(x) for _, x in d.iterrows()]] if len(d) else d
    if d.empty:
        st.info("No upcoming fights yet. They load twice a day.")
        return
    c = st.columns(2)
    show = c[0].selectbox("Show", ["Fights with a forecast", "Title fights", "My picks", "All fights"])
    find = c[1].text_input("Find a boxer").strip().lower()
    if find:
        d = d[(d["a"] + " " + d["b"]).str.lower().str.contains(find, regex=False)]
    elif show == "Fights with a forecast":
        d = d[d["forecast"].notna() | d["market"].notna()]
    elif show == "Title fights":
        d = d[d["title"].notna()]
    elif show == "My picks":
        d = d[d["you"].notna()]
    if d.empty:
        st.info("Nothing here. Try All fights.")
    for day, group in d.sort_values("starts_at").groupby("date"):
        day = datetime.fromisoformat(day)
        st.subheader(f"{day:%A, %B} {day.day}")
        for _, x in group.iterrows():
            card(x, cards)


def line_chart(d, x, y, x_title, y_format, rule, color, tooltip):
    axis = alt.Axis(tickMinStep=1, grid=False, format="d")
    base = alt.Chart(d).encode(x=alt.X(f"{x}:Q", title=x_title, axis=axis), y=alt.Y(f"{y}:Q", axis=alt.Axis(format=y_format, title=None, tickCount=5)),
                               color=color, tooltip=tooltip)
    flat = alt.Chart(pd.DataFrame({"y": [rule]})).mark_rule(color=MUTED, strokeDash=[4, 4]).encode(y="y:Q")
    st.altair_chart(flat + base.mark_line(strokeWidth=2) + base.mark_circle(size=64, opacity=1), width="stretch")


def results(d):
    waiting = d[d["winner"].isna()]
    waiting = waiting[[boxing.started(x) for _, x in waiting.iterrows()]] if len(waiting) else waiting
    waiting = waiting[waiting["you"].notna() | waiting["forecast"].notna()]
    if len(waiting):
        with st.expander(f"Waiting for {len(waiting)} result{'s' if len(waiting) > 1 else ''}"):
            st.caption("These usually fill in within a day or two. You can also click the winner.")
            for i, x in waiting.iterrows():
                st.write(f"{x['a']} vs {x['b']}, {x['date']}")
                for col, won in zip(st.columns(3), (x["a"], x["b"], "Draw")):
                    if col.button(won, key=f"{x['fight_id']}-{won}", width="stretch"):
                        d.loc[i, "winner"] = won
                        b = boxing.bets()
                        save("fights.csv", d)
                        if boxing.settle_bets(b, d):
                            save("bets.csv", b)
                        st.rerun()
    done = d[d["winner"].notna() & ~d["winner"].isin(["Draw", "No contest"])].sort_values("starts_at")
    done = done[done[["forecast", "you", "market"]].notna().any(axis=1)]
    if done.empty:
        st.info("Results show up here after the first fight with a forecast.")
        return
    won = (done["winner"] == done["a"]).astype(float)
    points, rows = [], []
    for who, (c, _) in WHO.items():
        ok = done[c].notna()
        if not ok.any():
            continue
        right = n = 0
        for spot, (i, x) in enumerate(done.iterrows(), 1):
            if ok[i] and x[c] != .5:
                n, right = n + 1, right + ((x[c] > .5) == (won[i] == 1))
                points.append({"Fight": spot, "Who": who, "Correct": right / n, "Record": f"{right}-{n - right}", "Last fight": f"{x['a']} vs {x['b']}"})
        miss = ((done.loc[ok, c] - won[ok]) ** 2).mean()
        both = ok & done["market"].notna()
        rows.append([who, int(ok.sum()), f"{((done.loc[ok, c] > .5) == (won[ok] == 1)).mean():.0%}", f"{miss:.3f}",
                     "" if not both.any() else f"{((done.loc[both, c] - won[both]) ** 2).mean():.3f} vs {((done.loc[both, 'market'] - won[both]) ** 2).mean():.3f}"])
    names = [w for w in WHO if any(p["Who"] == w for p in points)]
    st.subheader("Win percentage")
    line_chart(pd.DataFrame(points), "Fight", "Correct", "Finished fights", "%", .5,
               alt.Color("Who:N", scale=alt.Scale(domain=names, range=[WHO[w][1] for w in names]), legend=alt.Legend(orient="top", title=None) if len(names) > 1 else None),
               ["Who", alt.Tooltip("Correct:Q", format=".0%"), "Record", "Last fight"])
    st.dataframe(pd.DataFrame(rows, columns=["Who", "Fights", "Correct", "Brier score", "Against the odds"]), hide_index=True, width="stretch")
    st.caption("Brier score measures how good the percentages are, and lower is better. **Against the odds** compares the same fights: you want the first number to be smaller. "
               "Boxing has many mismatches, so a high Correct number alone doesn't mean much.")
    f = done[done["forecast"].notna()]
    if len(f):
        st.info("Can you trust the forecast? " + boxing.health(f["forecast"], won[f.index]))
    st.subheader("Finished fights")
    for _, x in done.iloc[::-1].head(40).iterrows():
        gave = lambda c: "" if pd.isna(x[c]) else f"{x[c] if x['winner'] == x['a'] else 1 - x[c]:.0%}"
        with st.expander(f"{x['winner']} beat {x['b'] if x['winner'] == x['a'] else x['a']}" + (f", {x['method']}" if pd.notna(x["method"]) else "") + f" · {x['date']}"):
            st.write("Chance given to the winner: " + ", ".join(f"{who.lower()} {gave(c)}" for who, (c, _) in WHO.items() if gave(c)) + ".")
            if pd.notna(x["why"]):
                st.write(f"**Your reason:** {x['why']}")


def bets_page():
    b = boxing.bets()
    settled, live = b[b["status"] != "Open"], b[b["status"] == "Open"]
    if b.empty:
        st.info("No bets logged yet. Open a fight and choose Log a bet, or add one below.")
    else:
        risked = settled.loc[settled["status"] != "Refunded", "stake"].sum()
        won, lost = int((settled["status"] == "Won").sum()), int((settled["status"] == "Lost").sum())
        c = st.columns(4)
        c[0].metric("Profit or loss", money(settled["profit"].sum()))
        c[1].metric("Return", f"{settled['profit'].sum() / risked:+.1%}" if risked else "None yet", help="Profit or loss as a share of everything you bet.")
        c[2].metric("Won-lost", f"{won}-{lost}")
        c[3].metric("Still open", money(live["stake"].sum()))
        if len(settled):
            st.subheader("Money won or lost")
            d = settled.sort_values(["date", "placed_at"]).reset_index(drop=True)
            d = pd.DataFrame({"Bet": range(1, len(d) + 1), "Total": d["profit"].cumsum(), "This bet": [money(v) for v in d["profit"]], "Pick": d["pick"]})
            d = pd.concat([pd.DataFrame([{"Bet": 0, "Total": 0.0, "This bet": "", "Pick": "Start"}]), d])
            d["Running total"] = [money(v) for v in d["Total"]]
            line_chart(d, "Bet", "Total", "Settled bets", "$,.0f", 0, alt.value(BLUE), ["Running total", "This bet", "Pick"])
    for i, x in live.sort_values("date").iterrows():
        with st.container(border=True):
            st.write(f"**{x['pick']}**, {money(x['stake'])} at {x['odds']:+.0f}")
            st.caption(f"{x['fight']} · {x['date']}")
            for col, status in zip(st.columns(3), ("Won", "Lost", "Refunded")):
                if col.button(status, key=f"bet-{i}-{status}", width="stretch"):
                    boxing.settle(b, i, status)
                    save("bets.csv", b)
                    st.rerun()
    if len(settled):
        st.subheader("Settled bets")
        rows = [[x["date"], x["fight"], x["pick"], f"{x['odds']:+.0f}", money(x["stake"]), x["status"], money(x["profit"])] for _, x in settled.sort_values("date", ascending=False).iterrows()]
        st.dataframe(pd.DataFrame(rows, columns=["Date", "Fight", "Pick", "Odds", "Amount", "Result", "Profit"]), hide_index=True, width="stretch")
    with st.expander("Add another bet"):
        with st.form("other-bet", clear_on_submit=True):
            what = st.text_input("Bet", placeholder="Usyk by decision")
            c = st.columns(3)
            when, odds = c[0].date_input("Date"), c[1].number_input("Odds", value=None, step=5, placeholder="-150")
            stake = c[2].number_input("Amount ($)", .01, value=None, step=5.0, placeholder="10")
            if st.form_submit_button("Add bet"):
                if not what or not stake or odds is None or abs(odds) < 100:
                    st.error("Fill in the bet, the amount, and American odds such as -150 or +130.")
                else:
                    save("bets.csv", store.add(b, {"placed_at": f"{datetime.now():%Y-%m-%d %H:%M}", "date": str(when), "fight": "Other bet", "pick": what,
                                                   "odds": odds, "stake": stake, "status": "Open"}, boxing.BET_NUMBERS))
                    st.rerun()
    if len(b):
        with st.expander("Delete a bet"):
            i = st.selectbox("Bet", b.index[::-1], format_func=lambda i: f"{b.loc[i, 'date']}: {b.loc[i, 'pick']}, {money(b.loc[i, 'stake'])}, {b.loc[i, 'status']}")
            if st.button("Delete this bet"):
                save("bets.csv", b.drop(index=i))
                st.rerun()


def add_fight(d):
    st.write("For fights that aren't listed.")
    with st.form("add", clear_on_submit=True):
        c = st.columns(2)
        a, b = c[0].text_input("Boxer 1").strip(), c[1].text_input("Boxer 2").strip()
        day, you = c[0].date_input("Date", min_value=datetime.now().date()), c[1].number_input("Your % for boxer 1", 1, 99, value=None)
        o1, o2 = c[0].number_input("Odds: boxer 1", value=None, step=5, placeholder="-150"), c[1].number_input("Odds: boxer 2", value=None, step=5, placeholder="+130")
        why = st.text_input("Why?")
        if st.form_submit_button("Save", type="primary"):
            odds = [o for o in (o1, o2) if o is not None]
            if not a or not b or you is None:
                st.error("Fill in both names and your percentage.")
            elif len(odds) == 1 or any(abs(o) < 100 for o in odds):
                st.error("Enter both odds in American style, or leave both empty.")
            else:
                market = boxing.implied(o1) / (boxing.implied(o1) + boxing.implied(o2)) if odds else None
                starts = datetime.combine(day, datetime.min.time()).astimezone(timezone.utc) + timedelta(hours=20)
                save("fights.csv", store.add(d, {"fight_id": f"mine-{datetime.now():%Y%m%d%H%M%S}", "starts_at": starts.isoformat(), "date": str(day), "a": a, "b": b,
                                                 "market": market, "first_market": market, "you": you / 100, "why": why or None, "source": "mine"}, boxing.FIGHT_NUMBERS))
                st.rerun()


all_fights = boxing.fights()
first, second, third, fourth = st.tabs(["Upcoming", "Results", "Bets", "Add a fight"])
with first:
    upcoming(all_fights, boxing.boxers())
with second:
    results(all_fights)
with third:
    bets_page()
with fourth:
    add_fight(all_fights)
st.divider()
st.caption("Data: [Boxerbook](https://boxerbook.com), including the forecast. Odds consensus via The Odds API. Records only: this app doesn't place bets.")
