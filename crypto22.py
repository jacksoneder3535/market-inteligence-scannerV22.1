import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
import pandas as pd
import requests
import streamlit as st
import claude_ai
import market_feeds as feeds
from ny import clock

TRANSFER="0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
RPC={"Ethereum":"https://ethereum-rpc.publicnode.com","Arbitrum":"https://arb1.arbitrum.io/rpc"}
EXPLORER={"Ethereum":"https://etherscan.io/tx/","Arbitrum":"https://arbiscan.io/tx/"}


def render_market(conn, profile):
    st.write("Check how a paper order compares with the displayed USD order book.")
    try:
        catalog=feeds.pairs()
        names=sorted(catalog)
        name=st.selectbox("Kraken spot market",names,index=names.index("XBT/USD") if "XBT/USD" in names else 0)
        book,trades,t=feeds.snapshot(catalog[name])
    except Exception:
        st.info("Kraken spot data is unavailable. Refresh to retry.");return
    st.caption(f"Kraken · {name} · fetched {clock(datetime.fromtimestamp(t,timezone.utc))}")
    newest=max((int(float(r[2])) for side in ("bids","asks") for r in book[side] if len(r)>2),default=0)
    if newest:
        st.caption("Latest displayed level update "+clock(pd.to_datetime(newest,unit="s",utc=True)))
        if t-newest>120: st.warning("Displayed levels have not updated for over two minutes. The estimate may be stale.")
    side=st.radio("Paper order side",["Buy","Sell"],horizontal=True)
    amount=st.number_input("Order value at midpoint (USD)",1.,1e8,1000.)
    fee=st.number_input("Estimated fee (%)",0.,5.,0.4)
    try: st.dataframe([feeds.estimate(book,side,amount,fee)],hide_index=True)
    except (ValueError,IndexError) as exc: st.info(str(exc))
    evidence={"Spot pair":name,"Fetched":t}
    if trades:
        buys=sum(float(x[0])*float(x[1]) for x in trades if x[3]=="b")
        total=sum(float(x[0])*float(x[1]) for x in trades)
        evidence.update({"Trades sampled":len(trades),"Buy-initiated share of sample USD":round(buys/total,3) if total else None,
                         "First observed trade":clock(pd.to_datetime(float(trades[0][2]),unit="s",utc=True)),
                         "Sample price change %":100*(float(trades[-1][0])/float(trades[0][0])-1)})
    try:
        ids={"PF_"+catalog[name],"PI_"+catalog[name]}
        instruments=[{k:r.get(k) for k in ["symbol","lastTime","fundingRate","openInterest"]} for r in feeds.futures() if str(r.get("symbol","")).upper() in ids]
        evidence["Kraken derivatives"]=instruments or "No matching perpetual contract returned"
    except Exception: evidence["Kraken derivatives"]="Feed unavailable"
    notes=[json.loads(raw) for raw, in conn.execute("SELECT note FROM protocol_notes WHERE profile=? ORDER BY rowid DESC",(profile,))]
    linked=[r for r in notes if r.get("Kraken pair")==name]
    if linked:
        evidence["Linked governance records (researcher attribution)"]=linked[:3]
    st.json(evidence)
    st.caption("Trade flow describes the observed sample. Funding and open interest describe the matched contract. The cause of a price move can remain unknown.")
    claude_ai.panel("Why is this coin moving?","Explain the observed move. Identify which evidence supports each interpretation. Say cause unknown when evidence is insufficient.",json.dumps(evidence), "crypto_move_"+catalog[name])


def rpc(chain,method,params):
    response=requests.post(RPC[chain],json={"jsonrpc":"2.0","id":1,"method":method,"params":params},timeout=10)
    response.raise_for_status()
    return response.json()["result"]


def receipt(chain,tx):
    if not re.fullmatch("0x[0-9a-fA-F]{64}",tx): raise ValueError("Enter a valid transaction hash.")
    data=rpc(chain,"eth_getTransactionReceipt",[tx])
    if not data or data.get("status")!="0x1": raise ValueError("No successful mined transaction found.")
    block=rpc(chain,"eth_getBlockByNumber",[data["blockNumber"],False])
    return data,int(block["timestamp"],16)


def governance(conn,profile):
    st.write("Follow a proposal from its public vote to execution and a token transfer. Supply the proposal and transaction records you want to investigate.")
    with st.form("gov"):
        name=st.text_input("Protocol and proposal")
        url=st.text_input("Public vote or proposal URL")
        pair=st.text_input("Optional Kraken pair for the related token",placeholder="AAVE/USD").strip().upper()
        promise=st.text_input("What measurable change did the proposal promise?")
        vote=st.selectbox("Vote status you verified in the linked record",["Proposed","Passed","Rejected"])
        chain=st.selectbox("Chain",list(RPC))
        tx=st.text_input("Execution transaction hash (optional)").strip()
        payout=st.text_input("Distribution transaction hash (optional)").strip()
        discover=st.checkbox("Search the first 2,000 blocks from execution for the first matching transfer")
        token=st.text_input("Token contract for distribution").strip().lower()
        recipient=st.text_input("Expected recipient address").strip().lower()
        decimals=st.number_input("Token decimals (verify against contract)",0,36,18)
        if st.form_submit_button("Save evidence"):
            try:
                if not name.strip() or not promise.strip() or urlparse(url).scheme!="https" or not urlparse(url).hostname:
                    raise ValueError("Enter a proposal, expected outcome and HTTPS vote URL.")
                rec=dict(Proposal=name,Vote=vote,Promise=promise,Source=url,Chain=chain,**{"Kraken pair":pair})
                if tx:
                    execution_data,execution=receipt(chain,tx)
                    rec.update(Execution=EXPLORER[chain]+tx,Executed=clock(pd.to_datetime(execution,unit="s",utc=True)))
                if discover:
                    if not tx or not all(re.fullmatch("0x[0-9a-f]{40}",v) for v in (token,recipient)):
                        raise ValueError("Supply the execution hash, token contract and expected recipient.")
                    first=int(execution_data["blockNumber"],16)
                    last=min(first+1999,int(rpc(chain,"eth_blockNumber",[]),16))
                    end=first
                    found=None
                    for begin in range(first,last+1,500):
                        end=min(begin+499,last)
                        logs=rpc(chain,"eth_getLogs",[{"address":token,"fromBlock":hex(begin),"toBlock":hex(end),"topics":[TRANSFER,None,"0x"+recipient[2:].zfill(64)]}])
                        ordered=sorted(logs,key=lambda log:(int(log["blockNumber"],16),int(log["logIndex"],16)))
                        found=next((log for log in ordered if len(log["topics"])==3 and (int(log["blockNumber"],16),int(log["transactionIndex"],16)) >= (first,int(execution_data["transactionIndex"],16))),None)
                        if found:break
                    rec["Searched blocks"]=f"{first}–{end}"
                    if found:
                        payout=found["transactionHash"]
                        rec["Outcome"]="First matching transfer observed from execution in searched blocks"
                    else:rec["Outcome"]="No matching transfer in searched blocks"
                if payout:
                    if not tx or not all(re.fullmatch("0x[0-9a-f]{40}",v) for v in (token,recipient)): raise ValueError("Supply the execution, token and recipient to check a distribution.")
                    data,stamp=receipt(chain,payout)
                    if (int(data["blockNumber"],16),int(data["transactionIndex"],16)) < (int(execution_data["blockNumber"],16),int(execution_data["transactionIndex"],16)): raise ValueError("Distribution predates this execution.")
                    amounts=[int(log["data"],16) for log in data["logs"] if log["address"].lower()==token and len(log["topics"])==3 and log["topics"][0].lower()==TRANSFER and log["topics"][2].lower()[-40:]==recipient[2:]]
                    if not amounts: raise ValueError("No matching token transfer to this recipient.")
                    from decimal import Decimal
                    rec.update(Distribution=EXPLORER[chain]+payout,Tokens=str(Decimal(sum(amounts)).scaleb(-int(decimals))),Recipient=recipient,Token=token,Distributed=clock(pd.to_datetime(stamp,unit="s",utc=True)))
                conn.execute("INSERT OR REPLACE INTO protocol_notes VALUES(?,?,?)",(profile,url,json.dumps(rec)))
            except Exception as exc: st.warning(str(exc) if isinstance(exc,ValueError) else "Receipt provider unavailable. Record was not saved.")
    st.caption("Vote status and the link between a proposal and a transaction are researcher-supplied. Receipt checks verify mined transactions and matching transfers. A transfer to the specified recipient can have other purposes. The search covers up to 2,000 blocks starting at execution.")
    for raw, in conn.execute("SELECT note FROM protocol_notes WHERE profile=? ORDER BY rowid DESC",(profile,)):
        rec=json.loads(raw)
        with st.expander(rec["Proposal"]+" · "+rec["Vote"]):
            st.json(rec)
