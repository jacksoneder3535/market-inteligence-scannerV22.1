"""One-session, long-only forward paper setups using completed five-minute bars."""
import json
import pandas as pd
import pandas_market_calendars as calendars
import streamlit as st
from market_feeds import candles, pairs
from ny import clock, ZONE


def session_end(market, now):
    local = now.tz_convert(ZONE)
    if market == "Crypto":
        return (local.normalize()+pd.DateOffset(days=1)).tz_convert("UTC")
    schedule = calendars.get_calendar("NYSE").schedule(local.date(), local.date())
    if not schedule.empty:
        row = schedule.iloc[0]
        if row.market_open <= now < row.market_close:
            return row.market_close
    return None


def settle(plan, bars, now):
    start, end = (pd.Timestamp(plan[k]) for k in ("issued","end"))
    five = pd.Timedelta(minutes=5)
    eligible = bars.loc[(bars.index > start) & (bars.index + five <= min(end,now))]
    first = start.floor("5min")+five
    if eligible.empty or eligible.index[0] != first:
        if now >= end:
            plan["Status"]="Expired · missing entry bar"
        return plan
    entry = float(eligible.iloc[0].Open)*(1+plan["slip"])
    plan.update(Entry=entry, Status="Open")
    stop, target = entry*(1-plan["stop"]), entry*(1+plan["target"])
    expected = first
    for t, r in eligible.iterrows():
        if t != expected:
            if now >= end:
                plan["Status"]="Unscored · missing bars"
            return plan
        expected += five
        if r.Open <= stop or r.Open >= target:
            price, why = r.Open, "Opening gap"
        elif r.Low <= stop:
            price, why = stop, "Stop"
        elif r.High >= target:
            price, why = target, "Target"
        elif t+five == end:
            price, why = r.Close, "Session close"
        else:
            continue
        fill = float(price)*(1-plan["slip"])
        qty = plan["size"]/(entry*(1+plan["fee"]))
        plan.update(Status="Closed", Exit=fill, Outcome=why, **{"Exit bar":clock(t),"Net P/L USD":qty*fill*(1-plan["fee"])-plan["size"]})
        return plan
    if now >= end:
        plan["Status"]="Unscored · missing closing bar"
    return plan


def render(conn, profile, stocks):
    st.write("Practice a long trade over one New York session. Your setup is recorded before the next five-minute bar opens.")
    market = st.radio("Market",["Stock","Crypto"],horizontal=True,key="daymarket")
    try:
        if market=="Crypto":
            catalog=pairs()
            label=st.selectbox("Kraken USD pair",sorted(catalog),index=sorted(catalog).index("XBT/USD") if "XBT/USD" in catalog else 0)
            asset=catalog[label]
        else:
            asset=st.selectbox("Stock ticker",list(dict.fromkeys(["SPY","ARGX"]+list(stocks))))
        bars=candles(market,asset)
        if bars.empty: raise ValueError()
    except Exception:
        bars=pd.DataFrame()
        st.info("Intraday feed unavailable. Existing setups are listed below.")
    if not bars.empty:
        latest=bars.index[-1]+pd.Timedelta(minutes=5)
        now=pd.Timestamp.now(tz="UTC")
        end=session_end(market,now)
        current=bars.loc[bars.index.tz_convert(ZONE).date==bars.index[-1].tz_convert(ZONE).date()].copy()
        typical=(current.High+current.Low+current.Close)/3
        current["Volume-weighted average"]=(typical*current.Volume).cumsum()/current.Volume.cumsum().replace(0,float("nan"))
        current.index=current.index.tz_convert(ZONE)
        st.caption(f'{"Kraken" if market=="Crypto" else "Yahoo Finance, regular session"} · latest completed bar ends {clock(latest)}')
        st.line_chart(current[["Close","Volume-weighted average"]])
        st.bar_chart(current.Volume)
        with st.form("dayplan"):
            reason=st.text_input("Why enter this trade?")
            a,b,c=st.columns(3)
            size=a.number_input("Paper dollars",10.,10000.,1000.)
            stop=b.number_input("Stop below entry (%)",0.05,50.,1.)
            target=c.number_input("Target above entry (%)",0.05,100.,2.)
            fee=st.number_input("Assumed fee per side (%)",0.,5.,0.1)
            slip=st.number_input("Assumed slippage per side (%)",0.,5.,0.2)
            valid=end is not None and latest<=now<=latest+pd.Timedelta(minutes=10) and now.floor("5min")+pd.Timedelta(minutes=10)<=end
            if not valid: st.caption("Setups open when fresh bars and a full future bar are available in this session.")
            if st.form_submit_button("Queue paper setup",disabled=not valid):
                if reason.strip():
                    plan=dict(issued=now.isoformat(),end=end.isoformat(),market=market,asset=asset,reason=reason,size=size,stop=stop/100,target=target/100,fee=fee/100,slip=slip/100,Status="Queued")
                    conn.execute("INSERT INTO day_plans(profile,plan) VALUES(?,?)",(profile,json.dumps(plan)))
                else: st.warning("Enter a reason to record the setup.")
    st.subheader("Day trading journal")
    plans=[]
    for i,raw in conn.execute("SELECT id,plan FROM day_plans WHERE profile=? ORDER BY id DESC",(profile,)).fetchall():
        p=json.loads(raw)
        if p["Status"] in ("Queued","Open"):
            try:
                p=settle(p,candles(p["market"],p["asset"]),pd.Timestamp.now(tz="UTC"))
                conn.execute("UPDATE day_plans SET plan=? WHERE id=? AND plan=?",(json.dumps(p),i,raw))
            except Exception:
                pass
        plans.append(dict(Asset=p["asset"],Issued=clock(p["issued"]),Reason=p["reason"],**{k:p.get(k) for k in ["Status","Entry","Exit","Outcome","Net P/L USD"]}))
    if plans:
        st.dataframe(plans,hide_index=True)
        st.download_button("Export day journal",pd.DataFrame(plans).to_csv(index=False),"day-journal.csv")
    else: st.info("Your first queued setup will appear here.")
    st.caption("Each setup is an independent simulation. Stops take precedence when both levels are touched in a bar. Gaps use the opening price. Missing bars can leave a setup unscored. Refresh this page to settle available bars.")
