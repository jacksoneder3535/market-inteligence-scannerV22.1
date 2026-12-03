import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import pandas as pd
import requests
import streamlit as st
import yfinance as yf
from catalysts import events
from daily import relevant
from ny import clock,table
from sources17 import load,get


def rank_snapshot(boards):
    current={}
    for market,board in boards.items():
        if board.empty: continue
        ranked=board.loc[board.Stage.ne("Check data")]
        for rank,r in enumerate(ranked.to_dict("records"),1):
            current[(market,r["Asset"])]=dict(stage=r["Stage"],research=rank,cap=r.get("Market cap rank"),week=r.get("7d %"),month=r.get("30d %"),volume=r.get("Relative volume"),daily_volume=r.get("24h volume"))
    return current


def normalize_url(url):
    p=urlsplit(str(url))
    query=urlencode([(k,v) for k,v in parse_qsl(p.query) if not k.lower().startswith("utm_") and k not in ("gclid","fbclid")])
    return urlunsplit((p.scheme,p.netloc,p.path,query,""))


def timeline(row,docs,trades,news):
    hits=relevant(row,docs,news,deduplicate=False)
    events_out=[]
    groups={}
    urls={}
    for h in hits.to_dict("records"):
        title=re.sub(r"\s+[-|–]\s+"+re.escape(str(h["source"]))+"$","",h["title"],flags=re.I)
        key=re.sub(r"\W+"," ",title.lower()).strip()
        url=normalize_url(h["url"])
        key=urls.setdefault(url,key) if url else key
        if key not in groups:
            groups[key]={"When":h["date"],"Event":"Disclosure / coverage","Detail":h["title"],"Source":h["url"],"Reports":0}
        groups[key]["Reports"]+=1
    events_out.extend(groups.values())
    if row["Market"]=="Stock" and not trades.empty:
        for r in trades[trades.ticker.eq(row["Asset"])].head(60).to_dict("records"):
            for col,kind in [("trade_date","Insider transaction"),("filing_date","SEC filing")]:
                if r.get(col):
                    events_out.append({"When":r[col],"Event":kind,"Detail":f'{r["owner_name"]} · {r["transaction_label"]} · {r["shares"]} shares',"Source":r["filing_url"],"Reports":1})
    df=pd.DataFrame(events_out,columns=["When","Event","Detail","Source","Reports"])
    df["order"]=pd.to_datetime(df.When,utc=True,format="mixed",errors="coerce")
    df=df.sort_values("order",ascending=False).drop(columns="order")
    df["When"]=df.When.map(clock)
    return df


@st.cache_data(ttl=21600,show_spinner=False)
def peer_ids(market,asset):
    if market=="Stock":
        info=yf.Ticker(asset).get_info()
        key=info.get("industryKey")
        if not key: raise ValueError("Industry unavailable")
        peers=yf.Industry(key).top_companies
        return info.get("industry",key),list(peers.index),"https://finance.yahoo.com/sectors/",info.get("sector")
    data=get("https://api.coingecko.com/api/v3/coins/"+asset,params={"localization":"false","tickers":"false","market_data":"false","community_data":"false","developer_data":"false"})
    categories=data.get("categories",[])
    catalog={c["name"]:c["category_id"] for c in get("https://api.coingecko.com/api/v3/coins/categories/list")}
    names=[c for c in categories if c in catalog and "portfolio" not in c.lower()]
    if not names: raise ValueError("Category unavailable")
    cat=names[0]
    peers=get("https://api.coingecko.com/api/v3/coins/markets",params={"vs_currency":"usd","category":catalog[cat],"per_page":100,"order":"market_cap_desc"})
    return cat,[p["id"] for p in peers],"https://www.coingecko.com/en/categories/"+catalog[cat],None


@st.cache_data(ttl=900,show_spinner=False)
def depth(asset):
    tickers=get("https://api.coingecko.com/api/v3/coins/"+asset+"/tickers",params={"depth":"true","page":1,"order":"volume_desc"}).get("tickers",[])
    return [{"Exchange":t.get("market",{}).get("name"),"Pair":f'{t.get("base")}/{t.get("target")}','Up 2% USD':t.get("cost_to_move_up_usd"),'Down 2% USD':t.get("cost_to_move_down_usd")} for t in tickers if not t.get("is_stale") and not t.get("is_anomaly") and t.get("cost_to_move_up_usd") is not None][:5]


SECTOR_ETFS={"Technology":"XLK","Financial Services":"XLF","Healthcare":"XLV","Consumer Cyclical":"XLY","Consumer Defensive":"XLP","Communication Services":"XLC","Industrials":"XLI","Energy":"XLE","Basic Materials":"XLB","Real Estate":"XLRE","Utilities":"XLU"}


@st.cache_data(ttl=900,show_spinner=False)
def sector_return(ticker,day):
    history=yf.Ticker(ticker).history(period="3mo",auto_adjust=True,timeout=10)
    close=history.Close.dropna()
    close=close[close.index.date<=day]
    if len(close)<22 or close.index[-1].date()!=day: return None
    return 100*(float(close.iloc[-1])/float(close.iloc[-22])-1)


def context(row,board,email):
    market,asset=row["Market"],row["Asset"]
    result={}
    try:
        label,ids,url,sector=peer_ids(market,asset)
        peers=board.loc[board.Asset.isin(set(ids)-{asset}) & board["Quote date"].eq(row["Quote date"]),"30d %"].dropna()
        result["Peer comparison"]={"Group":label,"Matched peers":len(peers),"Monthly median %":peers.median() if len(peers) else None,"Asset minus peers (pp)":row["30d %"]-peers.median() if len(peers) else None,"Source":url}
        if sector in SECTOR_ETFS:
            ticker=SECTOR_ETFS[sector]
            try: change=sector_return(ticker,row["Quote date"].date())
            except Exception: change=None
            result["Sector benchmark"]={"Sector":sector,"ETF":ticker,"Monthly return %":change,"Asset lead pp":row["30d %"]-change if change is not None else None,"Source":"https://finance.yahoo.com/quote/"+ticker}
    except Exception: result["Peer comparison"]="Provider unavailable"
    if market=="Crypto" or "@" in email:
        try:
            data,url=load("Protocol activity" if market=="Crypto" else "Company Facts",asset,str(pd.Timestamp.now().date()),email,"")
            result["Fundamentals"]={"Source":url,"Records":data.head(3).to_dict("records")}
        except Exception: result["Fundamentals"]="Provider unavailable"
    if market=="Crypto":
        result["Supply"]={k:row.get(k) for k in ["Circulating supply","Max supply","24h volume"]}
        try: result["Venue depth"]=depth(asset) or "No reported depth"
        except Exception: result["Venue depth"]="Provider unavailable"
    else: result["Stock dollar volume estimate"]=row.get("Price",0)*(row.get("Latest volume") or 0)
    return result


def render(boards,docs,trades,news,email):
    st.header("Asset evidence")
    market=st.radio("Market",["Stock","Crypto"],horizontal=True)
    board=boards.get(market,pd.DataFrame())
    if board.empty: st.info("Waiting for market data.");return
    asset=st.selectbox("Asset",board.Asset.tolist())
    row=board[board.Asset.eq(asset)].iloc[0]
    st.write(f'Monthly return {row["30d %"]:.2f}% · benchmark spread {row["vs benchmark (pp)"]:.2f} pp')
    if st.button("Load peer, liquidity and supply checks"):
        st.session_state["asset_context"]=(market,asset,context(row,board,email))
    saved=st.session_state.get("asset_context")
    if saved and saved[:2]==(market,asset): st.json(saved[2],expanded=True)
    cal=events()
    st.write("Upcoming events");table(cal[cal.Asset.isin([asset,"Market-wide"])].head(8),hide_index=True)
    st.write("Source timeline")
    st.caption("Identical headlines and canonical URLs are grouped. The report count includes matching collected records. Event dates from filings have day precision.")
    table(timeline(row,docs,trades,news),hide_index=True,column_config={"Source":st.column_config.LinkColumn("Original source")})


def movements(previous,current,boards,docs,trades,news):
    if not previous:
        st.info("The first scan sets the baseline. A second scan enables comparisons."); return
    market=st.radio("Rank changes in",["Stock","Crypto"],horizontal=True)
    rows=[]
    for key,r in current.items():
        if key[0]!=market or r["stage"]!="Review now": continue
        old=previous.get(key,{})
        rows.append({"Asset":key[1],"Previous research rank":old.get("research"),"Research rank":r["research"],"Places gained":old.get("research",r["research"])-r["research"],"Newly qualifies":old.get("stage")!="Review now","Market-cap rank":r["cap"],"Previous market-cap rank":old.get("cap"),"Weekly return %":r["week"],"Previous week %":old.get("week"),"Monthly return %":r["month"],"Relative volume ×":r["volume"],"Daily crypto volume USD":r["daily_volume"]})
    if not rows: st.info("No qualifying assets in this market."); return
    df=pd.DataFrame(rows).sort_values(["Newly qualifies","Places gained"],ascending=False)
    st.caption("Research rank orders scanned, comparable assets by screen stage and monthly benchmark lead. A wider scan can change rank even when the asset’s price is unchanged.")
    table(df,hide_index=True)
    asset=st.selectbox("Evidence for a ranked asset",df.Asset.tolist())
    board=boards[market]
    table(timeline(board[board.Asset.eq(asset)].iloc[0],docs,trades,news).head(5),hide_index=True,column_config={"Source":st.column_config.LinkColumn("Source")})
