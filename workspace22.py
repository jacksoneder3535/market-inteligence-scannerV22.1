import hashlib
import json
import re
import secrets
import pandas as pd
import streamlit as st
from briefing import build_briefing, research_context
from catalysts import events
from daily import relevant
from ny import clock, table
import claude_ai
import score22

CONDITIONS=["Price at or below","Price at or above","New SEC filing","24h USD volume at or above"]


def setup(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS day_plans(id INTEGER PRIMARY KEY, profile TEXT, plan TEXT);
    CREATE TABLE IF NOT EXISTS protocol_notes(profile TEXT,url TEXT,note TEXT,PRIMARY KEY(profile,url));
    CREATE TABLE IF NOT EXISTS watch_rules(id INTEGER PRIMARY KEY,profile TEXT,market TEXT,asset TEXT,kind TEXT,level REAL,created TEXT,thesis TEXT,hit TEXT);
    CREATE TABLE IF NOT EXISTS visits(profile TEXT PRIMARY KEY,stamp TEXT);
    """)
    if "research_code" not in st.session_state:
        st.session_state.research_code=secrets.token_urlsafe(20)
    with st.sidebar.expander("Save or reopen my workspace"):
        st.caption("Keep this private code to reopen your watch conditions, day journal and governance notes on this deployment.")
        st.code(st.session_state.research_code)
        with st.form("restore_code"):
            code=st.text_input("Existing workspace code",type="password")
            if st.form_submit_button("Reopen") and re.fullmatch(r"[A-Za-z0-9_-]{26,64}",code):
                st.session_state.research_code=code
                st.rerun()
    return hashlib.sha256(st.session_state.research_code.encode()).hexdigest()


def rules(conn,p):
    return pd.read_sql_query("SELECT * FROM watch_rules WHERE profile=? ORDER BY id DESC",conn,params=(p,))


def watchform(conn,p,row):
    with st.expander("Save a watch condition"):
        asset=row["Asset"]
        market=row["Market"]
        with st.form("watch_"+market+asset):
            kinds=CONDITIONS[:2]+[CONDITIONS[2 if market=="Stock" else 3]]
            kind=st.selectbox("Notify me when",kinds)
            level=st.number_input("Threshold in USD (unused for filings)",min_value=0.,value=float(row["Price"]) if pd.notna(row["Price"]) else 0.,format="%.8f")
            reason=st.text_input("What would this change for you?")
            if st.form_submit_button("Save condition"):
                if reason.strip() and (kind==CONDITIONS[2] or level>0):
                    conn.execute("INSERT INTO watch_rules(profile,market,asset,kind,level,created,thesis) VALUES(?,?,?,?,?,?,?)",(p,market,asset,kind,level,pd.Timestamp.now(tz="UTC").isoformat(),reason))
                    st.success("Saved to Watchlist.")
                else: st.info("Enter a reason and a positive price or volume threshold.")


def check_rules(conn,p,broad,docs,trades):
    if broad.empty:return
    for r in rules(conn,p).to_dict("records"):
        if r["hit"]:continue
        rows=broad[(broad.Asset==r["asset"])&(broad.Market==r["market"])]
        if rows.empty:continue
        row=rows.iloc[-1]
        kind=r["kind"]
        stamp=pd.to_datetime(row["Data date"],utc=True,errors="coerce")
        if kind==CONDITIONS[2]:
            mask=docs.category.str.startswith("SEC",na=False)
            names=[r["asset"]]+[v for v in [row.get("Company name")] if isinstance(v,str)]
            pattern=r"(?<!\w)(?:"+"|".join(re.escape(v) for v in names)+r")(?!\w)"
            hits=docs[mask & docs.title.str.contains(pattern,na=False)].published.tolist()
            if not trades.empty: hits+=trades[trades.ticker.eq(r["asset"])].filing_date.tolist()
            dates=pd.to_datetime(hits,utc=True,format="mixed",errors="coerce")
            stamp=dates.max() if len(dates) else pd.NaT
            ok=True
        else:
            field="24h volume" if kind==CONDITIONS[3] else "Price"
            value=row.get(field)
            ok=pd.notna(value) and (value<=r["level"] if kind==CONDITIONS[0] else value>=r["level"])
        if ok and pd.notna(stamp) and stamp>pd.Timestamp(r["created"]):
            conn.execute("UPDATE watch_rules SET hit=? WHERE id=? AND hit IS NULL",(stamp.isoformat(),r["id"]))


def today(conn,p,broad,docs,news):
    watch=rules(conn,p)
    assets=set(watch.asset)
    assets.update(k.split("/",1)[-1] for k in st.session_state.get("claude_book",{}).get("positions",{}))
    last=conn.execute("SELECT stamp FROM visits WHERE profile=?",(p,)).fetchone()
    key="visit_baseline_"+p
    if key not in st.session_state:st.session_state[key]=last[0] if last else None
    cutoff=st.session_state[key]
    st.caption("Since "+clock(cutoff) if cutoff else "First visit · developments from the past seven days")
    if not broad.empty:
        for row in broad[broad.Asset.isin(assets)].to_dict("records"):
            assets.update(v for v in (row.get("Company name"),row.get("Coin name")) if isinstance(v,str) and v)
    market=st.radio("Filter developments",["All","Stock","Crypto"],horizontal=True)
    items=[]
    for x in build_briefing(docs,news):
        found=pd.to_datetime(x["seen"],utc=True,errors="coerce")
        if cutoff and (pd.isna(found) or found<=pd.Timestamp(cutoff)): continue
        words=(x["title"]+" "+str(x["category"])).lower()
        is_crypto=bool(re.search(r"crypto|bitcoin|ethereum|token|blockchain|defi|stablecoin|solana",words))
        if market!="All" and (market=="Crypto")!=is_crypto:continue
        followed=any(re.search(r"(?<!\w)"+re.escape(a.lower())+r"(?!\w)",words) for a in assets)
        items.append((followed,x))
    for _,x in sorted(items,key=lambda z:z[0],reverse=True)[:5]:
        st.markdown("**"+x["title"]+"**")
        st.write(research_context(x)[0])
        st.caption(f'{x["source"]} · {clock(x["date"])} · {x["date_type"]}')
        if x["url"].startswith(("https://","http://")): st.link_button("Read source",x["url"])
    if not items:st.info("No matching new developments in the collected feeds.")
    for r in watch.dropna(subset=["hit"]).to_dict("records"):
        if (market=="All" or r["market"]==market) and (not cutoff or r["hit"]>cutoff):
            st.success(f'{r["asset"]} · {r["kind"]} · {clock(r["hit"])} — {r["thesis"]}')
    conn.execute("INSERT OR REPLACE INTO visits VALUES(?,?)",(p,pd.Timestamp.now(tz="UTC").isoformat()))


def explore(conn,p,broad,docs,trades,news):
    if broad.empty:
        st.info("Run a market batch under Scan controls to populate Explore.");return
    rows=broad.to_dict("records")
    def label(i):
        r=rows[i]
        names=[r.get(k) for k in ["Company name","Coin name","Symbol"] if isinstance(r.get(k),str)]
        return " · ".join(dict.fromkeys([r["Asset"]]+names+[r["Market"]]))
    idx=st.selectbox("Search companies, coins and protocols",range(len(rows)),format_func=label)
    r=rows[idx]
    st.metric("Last observed USD",f'{r["Price"]:,.6g}' if pd.notna(r["Price"]) else "Unavailable")
    st.caption("Quote as of "+clock(r["Data date"]))
    if r["Market"]=="Stock" and r["Asset"]=="ARGX":
        with st.expander("argenx filings, competitors and what would change the thesis"):
            from argx22 import example
            example()
    watchform(conn,p,r)
    compare=st.multiselect("Compare assets",range(len(rows)),format_func=label,max_selections=4)
    fields=["Market","Asset","Price","1d %","7d %","30d %","Market cap","Data date"]
    table(pd.DataFrame([r]+[rows[i] for i in compare if i!=idx]).reindex(columns=fields),hide_index=True)
    evidence=relevant(r,docs,news).head(5)
    events_df=events()
    upcoming=events_df[events_df.Asset.isin([r["Asset"],"Market-wide"])].head(3)
    st.subheader("Latest evidence and next event")
    if evidence.empty:st.caption("No matched disclosures or headlines in the collected evidence.")
    else: table(evidence[["title","published","url"]],hide_index=True,column_config={"url":st.column_config.LinkColumn("Source")})
    if upcoming.empty: st.caption("No upcoming event in the loaded calendar.")
    else: table(upcoming,hide_index=True)
    week,month=r.get("7d %"),r.get("30d %")
    for value,period in [(week,"week"),(month,"month")]:
        if pd.notna(value):st.write(f'{"Supporting momentum" if value>0 else "Counterpoint" if value<0 else "Unchanged"} · {period} return {value:+.2f}%.')
    st.write("What would change the view? Check whether the next disclosure supports the thesis and whether weekly strength persists. Save a measurable condition above.")
    if r["Market"]=="Stock":
        with st.expander("What growth does this valuation require?"):
            st.caption("Illustrative five-year scenario with constant shares, no dividends and a terminal earnings multiple. Enter trailing sales from a filing.")
            sales=st.number_input("Trailing annual sales (USD billions)",0.,value=0.,key="sales_"+r["Asset"])
            margin=st.number_input("Assumed year-five net margin (%)",0.1,100.,20.)
            multiple=st.number_input("Assumed year-five price / earnings",1.,200.,25.)
            discount=st.number_input("Required annual return (%)",0.,100.,10.)
            cap=r.get("Market cap")
            if sales and pd.notna(cap) and cap>0:
                needed=cap*(1+discount/100)**5/(multiple*margin/100)
                st.metric("Required annual sales growth",f'{100*((needed/(sales*1e9))**.2-1):+.1f}%')
    q=st.text_input("Ask Claude about this asset",value="What supports the thesis, what challenges it, and what would change your view?",key="asset_question")
    payload=json.dumps({"asset":r["Asset"],"market observations":{k:r.get(k) for k in fields},"dated sources":evidence.to_dict("records"),"next events":upcoming.to_dict("records")},default=str)
    claude_ai.panel("Ask Claude",q,payload,"explore_"+r["Market"]+r["Asset"])


def watchlist(conn,p):
    df=rules(conn,p)
    if df.empty:st.info("Open Explore, select an asset and save a watch condition.");return
    for k in ["created","hit"]:df[k]=df[k].map(clock)
    st.dataframe(df[["asset","kind","level","thesis","created","hit"]],hide_index=True)
    st.caption("Conditions evaluate against collected observations while the scanner runs. A dash means the condition has not been observed.")


def scorecard(conn):
    df=score22.results(conn)
    market=st.radio("Signal market",["All","Stock","Crypto"],horizontal=True)
    if market!="All":df=df[df.market==market]
    high=st.checkbox("High-risk signals only (absolute weekly move of at least 10%)")
    if high:
        week=pd.to_numeric(df.reason.str.extract(r"Week ([+-]?[\d.]+)",expand=False),errors="coerce")
        df=df[week.abs()>=10]
    done=df.dropna(subset=["Excess pp"])
    a,b,c=st.columns(3)
    a.metric("Signals recorded",len(df));b.metric("Scored",len(done));c.metric("Beat benchmark",f'{100*done["Excess pp"].gt(0).mean():.0f}%' if len(done) else "Pending")
    st.caption("New Review now signals enter at the next observed, benchmark-aligned quote. Exit is the first aligned observation at least seven calendar days later. Both legs include 0.30% modeled costs per side. Benchmarks are SPY and bitcoin. Daily stock observations use the provider’s session date.")
    for k in ["issued","entry_time","exit_time"]:df[k]=df[k].map(clock)
    st.dataframe(df.drop(columns="id"),hide_index=True)
    st.download_button("Export all displayed signals",df.to_csv(index=False),"forward-scorecard.csv")
