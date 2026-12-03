"""Original-source research leads. All lookups run on explicit user action."""
import hashlib
import json
import re
from urllib.parse import quote
import requests
import streamlit as st
from bs4 import BeautifulSoup
import claude_ai

FORUMS={"Aave":"https://governance.aave.com","Arbitrum":"https://forum.arbitrum.foundation"}
TERMS=re.compile(r"covenant|liquidity|royalt|milestone|clinical trial|customer concentration|material agreement|termination|cash flow|supply agreement|backlog|dilution|royalty",re.I)


def fetch(url,params=None,agent="PublicMarketResearch/1.0"):
    response=requests.get(url,params=params,headers={"User-Agent":agent},timeout=(4,12))
    response.raise_for_status()
    return response


def passages(html):
    soup=BeautifulSoup(html,"html.parser")
    for node in soup.select("script,style,ix\\:header"): node.decompose()
    text=re.sub(r"\s+"," ",soup.get_text(" ",strip=True))
    sentences=re.split(r"(?<=[.!?])\s+(?=[A-Z])",text)
    hits=[s for s in sentences if 50<len(s)<1800 and TERMS.search(s)]
    return " ".join(dict.fromkeys(hits[:5]))[:3300]


@st.cache_data(ttl=1800,show_spinner=False)
def filings(cik,email):
    agent="Market Intelligence "+email
    recent=fetch(f"https://data.sec.gov/submissions/CIK{cik}.json",agent=agent).json()["filings"]["recent"]
    records=[]
    for form,acc,day,doc in zip(*(recent[k] for k in ["form","accessionNumber","filingDate","primaryDocument"])):
        if form not in {"8-K","10-Q","10-K","20-F","6-K"}: continue
        link=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-','')}/{quote(doc,safe='/')}"
        records.append(dict(title=f"{form} filing",date=day,url=link,detail="Filing index record; open the document for its contents."))
        if len(records)>=8:break
    return records


@st.cache_data(ttl=3600,show_spinner=False)
def filing_text(link,email):
    return passages(fetch(link,agent="Market Intelligence "+email).text)


@st.cache_data(ttl=1800,show_spinner=False)
def studies(sponsor):
    result=fetch("https://clinicaltrials.gov/api/v2/studies",{"query.spons":sponsor,"sort":"LastUpdatePostDate:desc","pageSize":12}).json()
    rows=[]
    for study in result.get("studies",[]):
        p=study["protocolSection"];i=p["identificationModule"];status=p["statusModule"];design=p.get("designModule",{})
        detail={"Sponsor":p.get("sponsorCollaboratorsModule",{}).get("leadSponsor",{}).get("name"),"Status":status.get("overallStatus"),"Enrollment":design.get("enrollmentInfo"),"Primary completion":status.get("primaryCompletionDateStruct"),"Results posted":study.get("hasResults"),"Primary outcomes":p.get("outcomesModule",{}).get("primaryOutcomes",[])[:2]}
        rows.append(dict(title=i["briefTitle"],date=status.get("lastUpdatePostDateStruct",{}).get("date",""),url="https://clinicaltrials.gov/study/"+i["nctId"],detail=json.dumps(detail,ensure_ascii=False)[:3000]))
    return rows


@st.cache_data(ttl=900,show_spinner=False)
def topics(project):
    base=FORUMS[project]
    topics=fetch(base+"/latest.json").json()["topic_list"]["topics"]
    return [dict(title=t["title"],date=t.get("created_at","")[:10],url=f"{base}/t/{t['slug']}/{int(t['id'])}",detail="Governance forum discussion. Verify vote and execution status.") for t in topics if not t.get("pinned")][:15]


@st.cache_data(ttl=1800,show_spinner=False)
def first_post(link):
    posts=fetch(link+".json").json()["post_stream"]["posts"]
    return BeautifulSoup(posts[0]["cooked"],"html.parser").get_text(" ",strip=True)[:3300] if posts else ""


def render(email,ticker_map):
    st.header("Original-source research")
    st.write("Search the records behind a headline. Each brief links to its source and distinguishes observed facts from possible explanations.")
    source=st.radio("Research source",["Company filings","Clinical trial updates","Crypto governance"],horizontal=True)
    if source=="Company filings": query=st.text_input("US-listed ticker","ARGX").strip().upper()
    elif source=="Clinical trial updates": query=st.text_input("Sponsor or collaborator name","argenx").strip()
    else: query=st.selectbox("Project forum",list(FORUMS))
    identity=(source,query)
    if st.button("Find original records",disabled=not query):
        try:
            if source=="Company filings":
                if "@" not in email: raise ValueError("Enter your SEC contact email in the sidebar.")
                company=ticker_map("Market Intelligence "+email).get(query)
                if not company: raise ValueError("Ticker missing from the SEC directory.")
                rows=filings(company["cik"],email)
            elif source=="Clinical trial updates": rows=studies(query)
            else: rows=topics(query)
            st.session_state["original_records"]=(identity,rows)
        except (requests.RequestException,ValueError,KeyError,IndexError) as e:
            st.warning(str(e) if isinstance(e,ValueError) else "Source unavailable. Try again later.");return
    saved=st.session_state.get("original_records")
    if not saved or saved[0]!=identity:return
    rows=saved[1]
    if not rows:st.info("No records returned for this search.");return
    pick=st.selectbox("Record to investigate",range(len(rows)),format_func=lambda j:f'{rows[j]["date"]} · {rows[j]["title"]}')
    record=rows[pick].copy();st.link_button("Open original record",record["url"])
    try:
        if source=="Company filings":
            record["detail"]=filing_text(record["url"],email) or "No matching passages extracted. Review the original filing and its exhibits."
        elif source=="Crypto governance":record["detail"]=first_post(record["url"]) or record["detail"]
    except (requests.RequestException,ValueError,KeyError,IndexError):st.warning("Only record metadata is available.")
    st.write(record["detail"])
    checks={"Company filings":"Check whether the terms are new versus the previous filing, and whether amounts are material relative to cash or revenue.","Clinical trial updates":"Check Study Record History for changes to enrollment, endpoints, or dates. Update dates alone do not establish what changed or how a trial performed.","Crypto governance":"Check whether the proposal reached a vote and executed on-chain. Estimate which parties would receive or pay the proposed fees."}
    st.write(checks[source])
    question=st.text_input("Question about this record",placeholder="What could this mean for the company or protocol?")
    prompt=f"Interpret this {source} record for {query}. {question[:600]} Give a short fact summary, two competing explanations, potential financial impact and a concrete follow-up that distinguishes them. Cite the supplied URL. Treat sponsor matches and forum claims cautiously. Do not infer a historical change without comparative evidence, or claim low market awareness. If only metadata is supplied identify what remains unknown."
    key=hashlib.sha256((prompt+record["url"]+record["detail"]).encode()).hexdigest()[:16]
    claude_ai.panel("Summarize findings and possible implications",prompt,json.dumps(record,ensure_ascii=False),"original_"+key)
