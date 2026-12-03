import re
import pandas as pd
import streamlit as st

ZONE="America/New_York"


def clock(value):
    if value is None or pd.isna(value): return "—"
    if re.fullmatch(r"\d{4}-\d\d-\d\d",str(value)): return str(value)
    stamp=pd.to_datetime(value,utc=True,errors="coerce")
    return str(value) if pd.isna(stamp) else stamp.tz_convert(ZONE).strftime("%b %d, %Y %I:%M %p %Z")


def table(data,*args,**kwargs):
    if isinstance(data,pd.DataFrame):
        data=data.copy()
        for col in data:
            if str(col).lower()=="time" and data[col].astype(str).str.fullmatch(r"\d{2}:\d{2} [AP]M E[DS]T|nan|").all(): continue
            if str(col).lower() in {"recorded utc","published","seen","first_seen","checked","scanned_at","time","collected","timestamp","data date","entry quote date","last quote"}:
                if col=="Data date" and "Market" in data:
                    crypto=data.Market.eq("Crypto")
                    data[col]=data[col].astype(object)
                    data.loc[crypto,col]=data.loc[crypto,col].map(clock)
                    data.loc[~crypto,col]=data.loc[~crypto,col].astype(str).str[:10]
                elif col=="Data date" and "Ticker" in data: data[col]=data[col].astype(str).str[:10]
                else: data[col]=data[col].map(clock)
        data=data.rename(columns={"Recorded UTC":"Recorded (New York)"})
    return st.dataframe(data,*args,**kwargs)
