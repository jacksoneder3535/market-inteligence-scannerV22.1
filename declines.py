"""Broad market decline screening. Public sources, rotating batches."""
from ny import table as ny_table, clock
import time
import threading
from email.utils import parsedate_to_datetime
import requests
import pandas as pd
import streamlit as st
import yfinance as yf

@st.cache_data(ttl=86400,show_spinner=False)
def universe():
    query=yf.EquityQuery("and",[
        yf.EquityQuery("is-in",["exchange","NMS","NGM","NCM","NYQ","ASE"]),
        yf.EquityQuery("gt",["intradaymarketcap",0])])
    caps={}
    names={}
    for offset in range(0,1500,250):
        result=yf.screen(query,offset=offset,size=250,sortField="intradaymarketcap",sortAsc=False)
        quotes=result.get("quotes",[])
        for q in quotes:
            cap=q.get("marketCap")
            if q.get("quoteType","EQUITY")=="EQUITY" and q.get("symbol") and isinstance(cap,(float,int)) and cap>0:
                caps[q["symbol"]]=cap
                names[q["symbol"]]=q.get("longName") or q.get("shortName") or q["symbol"]
        if len(caps)>=1000 or len(quotes)<250: break
    if len(caps)<1000:
        raise ValueError(f"Incomplete equity ranking ({len(caps)}/1000).")
    ranked=sorted(caps,key=lambda symbol:(-caps[symbol],symbol))[:1000]
    return {ticker:(i,caps[ticker]) for i,ticker in enumerate(ranked,1)},pd.Timestamp.now(tz="UTC").isoformat(),names

@st.cache_data(ttl=900,show_spinner=False)
def stock_batch(symbols):
    data=yf.download(symbols,period="6mo",interval="1d",auto_adjust=True,group_by="ticker",threads=4,progress=False,timeout=12)
    rows=[]
    for ticker in symbols:
        try:
            h=data[ticker] if isinstance(data.columns,pd.MultiIndex) else data
            c=h.Close.dropna()
            if len(c)<2: continue
            row={"Asset":ticker,"Name":ticker,"Market":"Stock","Price":float(c.iloc[-1]),"Data date":str(c.index[-1]),"Checked":pd.Timestamp.now(tz="UTC").isoformat()}
            for days,n in [(1,1),(7,5),(30,21),(90,63)]:
                row[f"{days}d %"]=float((c.iloc[-1]/c.iloc[-n-1]-1)*100) if len(c)>n and c.iloc[-n-1]>0 else None
            v=h.Volume.dropna(); prior=v.iloc[-21:-1].mean()
            row.update({"SMA20":c.tail(20).mean() if len(c)>=20 else None,"SMA50":c.tail(50).mean() if len(c)>=50 else None,"50-session change %":(c.iloc[-1]/c.iloc[-51]-1)*100 if len(c)>50 else None,"Latest volume":v.iloc[-1] if len(v) else None,"Relative volume":v.iloc[-1]/prior if len(v)>20 and prior>0 else None,"Gap %":(h.Open.dropna().iloc[-1]/c.iloc[-2]-1)*100,"Daily volatility %":c.pct_change().tail(20).std()*100})
            rows.append(row)
        except (KeyError,IndexError,TypeError,ValueError): continue
    return rows

@st.cache_resource
def crypto_gate():
    return {"lock": threading.Lock(), "until": 0, "failures": 0, "pages": {}}

class CryptoCooldown(Exception):
    pass

def crypto_batch(page):
    gate=crypto_gate()
    with gate["lock"]:
        now=time.time()
        cached=gate["pages"].get(page)
        if cached and now-cached[0]<900:
            return cached[1]
        if now<gate["until"]:
            raise CryptoCooldown(f"Crypto provider cooling down; retry in {int(gate['until']-now)+1}s. Previous data retained.")
        try:
            rows=_request_crypto(page)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code!=429: raise
            gate["failures"]+=1
            delay=min(3600,300*2**min(gate["failures"]-1,4))
            retry=exc.response.headers.get("Retry-After", "")
            try: delay=max(delay,float(retry))
            except ValueError:
                try: delay=max(delay,parsedate_to_datetime(retry).timestamp()-time.time())
                except (ValueError,TypeError,OverflowError): pass
            gate["until"]=time.time()+delay
            raise CryptoCooldown(f"CoinGecko rate limit; paused for {int(delay)}s. Previous data retained.") from None
        gate["failures"]=0
        gate["until"]=time.time()+60
        gate["pages"][page]=(time.time(),rows)
        return rows

def _request_crypto(page):
    params={"vs_currency":"usd","order":"market_cap_desc","per_page":250,"price_change_percentage":"24h,7d,30d,90d"}
    if isinstance(page,tuple): params["ids"]=",".join(page)
    else: params["page"]=page
    r=requests.get("https://api.coingecko.com/api/v3/coins/markets",params=params,timeout=20)
    r.raise_for_status()
    rows=[]
    for c in r.json():
        row={"Market cap rank":c.get("market_cap_rank"),"Asset":c["id"],"Name":c["name"]+" ("+c["symbol"].upper()+")","Market":"Crypto","Price":c.get("current_price"),"Data date":c.get("last_updated"),"Checked":pd.Timestamp.now(tz="UTC").isoformat()}
        for days,key in [(1,"24h"),(7,"7d"),(30,"30d"),(90,"90d")]:
            row[f"{days}d %"]=c.get(f"price_change_percentage_{key}_in_currency")
        row.update({"Symbol":c["symbol"].upper(),"Coin name":c["name"],"Market cap":c.get("market_cap"),"Circulating supply":c.get("circulating_supply"),"Max supply":c.get("max_supply"),"24h volume":c.get("total_volume")})
        rows.append(row)
    return rows

def scan(priority=(),watch=()):
    st.subheader("Shared market coverage")
    st.caption("Top 1,000 stock listings on Nasdaq, NYSE and NYSE American, and top 1,000 CoinGecko assets by reported market cap. SPY supplies the stock benchmark. Stocks use daily adjusted closes (1/5/21/63 trading sessions); crypto uses calendar-day returns. Not live intraday alerts.")
    enabled=st.checkbox("Enable rotating broad-market scans",value=True,key="decline_enable")
    batch=st.selectbox("Stocks per scan",[50,100,200,250],index=3,key="decline_batch")
    state=st.session_state.setdefault("ranked_state",{"cursor":0,"page":1,"rows":{},"last":0,"status":""})
    manual=st.button("Scan next batch",key="decline_manual")
    if manual or (enabled and time.time()-state["last"]>=300):
        state["last"]=time.time()
        errors=[]
        with st.spinner("Checking next stock and crypto batches..."):
            try:
                try:
                    ranks,asof,st.session_state["stock_directory"]=universe()
                    state["ranks"],state["asof"]=ranks,asof
                except Exception:
                    if not state.get("ranks"): raise
                    ranks,asof=state["ranks"],state["asof"]
                    errors.append("Stock ranking refresh failed; using last dated ranking.")
                symbols=list(ranks)
                for key in list(state["rows"]):
                    if key[0]=="Stock" and key[1] not in ranks and key[1]!="SPY": del state["rows"][key]
                    elif key[0]=="Stock" and key[1] in ranks:
                        state["rows"][key].update({"Market cap rank":ranks[key[1]][0],"Market cap":ranks[key[1]][1]})
                if not symbols: raise ValueError("Empty stock universe")
                start=state["cursor"]%len(symbols)
                selected=[symbols[(start+i)%len(symbols)] for i in range(min(batch,len(symbols)))]
                leaders=st.session_state.get("priority_candidates",{}).get("Stock",[])
                watch_offset=state.get("watch_offset",0)
                rotating=[watch[(watch_offset+i)%len(watch)] for i in range(min(15,len(watch)))]
                urgent=list(dict.fromkeys(["SPY"]+leaders+list(priority)+rotating))
                state["watch_offset"]=watch_offset+len(rotating)
                selected=list(dict.fromkeys([x for x in urgent if x=="SPY" or x in ranks]+selected))
                state.setdefault("attempted",set()).intersection_update(ranks)
                state["attempted"].update(x for x in selected if x in ranks)
                rows=stock_batch(selected)
                sweep=state.setdefault("stock_sweep",{"asof":asof,"seen":set(),"rows":{}})
                if sweep["asof"]!=asof:
                    sweep={"asof":asof,"seen":set(),"rows":{}};state["stock_sweep"]=sweep
                sweep["seen"].update(set(selected)&set(ranks))
                for row in rows:
                    rank,cap=ranks.get(row["Asset"],(None,None))
                    row.update({"Market cap rank":rank,"Market cap":cap})
                    state["rows"][("Stock",row["Asset"])]=row
                    sweep["rows"][row["Asset"]]=dict(row)
                if len(sweep["seen"])==len(ranks):
                    state.setdefault("finished",{})["Stock"]=(time.time(),list(sweep["rows"].values()))
                    del state["stock_sweep"]
                state["cursor"]=(start+batch)%len(symbols)
                if len(rows)<len(selected): errors.append(f"Stock coverage: {len(rows)}/{len(selected)} symbols available; missing symbols skipped for this pass.")
                state["universe_size"]=len(symbols)
            except Exception as exc: errors.append("Stock scan: "+str(exc))
            try:
                page=state["page"]
                rows=crypto_batch(page)
                if not rows: raise ValueError("Empty crypto ranking page; will retry.")
                low,high=250*(page-1)+1,250*page
                valid=[r for r in rows if isinstance(r.get("Market cap rank"),int) and low<=r["Market cap rank"]<=high]
                if not valid: raise ValueError("No valid ranked assets on this page.")
                for k,r in list(state["rows"].items()):
                    if k[0]=="Crypto" and low<=r["Market cap rank"]<=high: del state["rows"][k]
                occupied=set()
                for r in valid:
                    if r["Market cap rank"] not in occupied:
                        state["rows"][("Crypto",r["Asset"])]=r
                        occupied.add(r["Market cap rank"])
                state.setdefault("crypto_pages",{})[page]=valid[0]["Checked"]
                if page==4:
                    state.setdefault("finished",{})["Crypto"]=(time.time(),[dict(r) for (m,_),r in state["rows"].items() if m=="Crypto"])
                state["page"]=page%4+1
            except Exception as exc: errors.append("Crypto scan: "+str(exc))
        state["status"]="; ".join(errors) or "Batch completed."
    st.session_state["decline_state"]=state
    st.write(state["status"])
    priced=sum(1 for (market,asset),r in state["rows"].items() if market=="Stock" and asset!="SPY" and r.get("Price",0)>0)
    st.caption(f"Stock ranking: {clock(state.get('asof','pending'))} · {len(state.get('attempted',()))}/1,000 attempted · {priced} priced.")
    stamps=state.get("crypto_pages",{})
    crypto_priced=sum(1 for k,r in state["rows"].items() if k[0]=="Crypto" and (r.get("Price") or 0)>0)
    st.caption(f"Crypto: {len(stamps)}/4 ranking pages loaded · {crypto_priced}/1,000 priced · latest page {clock(max(stamps.values(),default='pending'))}.")
    frame=pd.DataFrame(list(state["rows"].values()))
    if not frame.empty:
        spy=frame[(frame.Market=='Stock')&(frame.Asset=='SPY')]
        stamps=pd.to_datetime(frame["Data date"],utc=True,errors="coerce",format="mixed")
        frame["Quote age (days)"]=(pd.Timestamp.now(tz="UTC").floor("D")-stamps.dt.floor("D")).dt.days
        if not spy.empty:
            frame['Relative daily %']=frame['1d %']-spy.iloc[0]['1d %']
            frame.loc[frame.Market!='Stock','Relative daily %']=None
    return frame

def render(frame):
    st.subheader("Market decline scanner")
    if frame.empty:
        st.info("Enable scanning or scan the next batch to populate results.")
        return
    state=st.session_state["decline_state"]
    a,b,c=st.columns(3)
    a.metric("Stock universe",state.get("universe_size","Unknown"))
    b.metric("Stocks with data",int((frame.Market=="Stock").sum()))
    c.metric("Crypto with data",int((frame.Market=="Crypto").sum()))
    st.caption("Coverage accumulates in this browser session; restarting or disconnecting can reset results. Older batches may be stale. No new permanent database.")
    market=st.selectbox("Asset class",["All","Stock","Crypto"],key="decline_market")
    window=st.selectbox("Decline period",[1,7,30,90],format_func=lambda n:f"{n} days",key="decline_window")
    cutoff=st.slider("Minimum decline (%)",1,90,{1:5,7:10,30:15,90:25}[window],key=f"decline_cutoff{window}")
    view=frame.copy()
    if market!="All": view=view[view.Market==market]
    col=f"{window}d %"
    view[col]=pd.to_numeric(view[col],errors="coerce")
    view=view[view[col]<=-cutoff].sort_values(col)
    st.metric("Matching declines",len(view))
    ny_table(view,use_container_width=True,hide_index=True)
    st.download_button("Export decline results",view.to_csv(index=False),"declines.csv","text/csv")
    if not view.empty:
        st.bar_chart(view.head(20).set_index("Name")[col])
    st.caption("Research next: verify the quote and date, check earnings or official disclosures, compare with sector/market performance, and consider liquidity, splits and missing data. A decline alone does not establish value or predict recovery.")
