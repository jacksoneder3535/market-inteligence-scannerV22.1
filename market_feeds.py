"""Read-only Kraken feeds and displayed-book estimates."""
import math
import time
import pandas as pd
import requests
import streamlit as st

SPOT = "https://api.kraken.com/0/public/"


def spot(method, **params):
    response = requests.get(SPOT + method, params=params, timeout=(8, 15))
    response.raise_for_status()
    data = response.json()
    if data.get("error"):
        raise ValueError(", ".join(data["error"]))
    return data["result"]


@st.cache_data(ttl=3600, show_spinner=False)
def pairs():
    return {r["wsname"]: r["altname"] for r in spot("AssetPairs").values()
            if r.get("wsname", "").endswith("/USD") and r.get("status") == "online"}


@st.cache_data(ttl=12, show_spinner=False)
def snapshot(pair):
    book = next(iter(spot("Depth", pair=pair, count=100).values()))
    stamp = time.time()
    try:
        data = spot("Trades", pair=pair, count=200)
        trades = next(v for k, v in data.items() if k != "last")
    except (requests.RequestException, ValueError, StopIteration):
        trades = []
    return book, trades, stamp


@st.cache_data(ttl=30, show_spinner=False)
def futures():
    response = requests.get("https://futures.kraken.com/derivatives/api/v3/tickers", timeout=8)
    response.raise_for_status()
    return response.json()["tickers"]


def estimate(book, side, dollars, fee_pct):
    asks, bids = book["asks"], book["bids"]
    mid = (float(asks[0][0]) + float(bids[0][0])) / 2
    if mid <= 0 or float(asks[0][0]) < float(bids[0][0]) or dollars <= 0:
        raise ValueError("Invalid displayed book or order.")
    remaining, quantity, gross = dollars / mid, 0., 0.
    for level in (asks if side == "Buy" else bids):
        price, size = map(float, level[:2])
        if not all(math.isfinite(n) and n > 0 for n in (price, size)):
            continue
        take = min(remaining, size)
        gross += take * price
        quantity += take
        remaining -= take
        if remaining <= 1e-12:
            break
    if remaining > 1e-10 or not quantity:
        raise ValueError("Displayed depth cannot fill the requested size.")
    cost = (gross - dollars) * (1 if side == "Buy" else -1)
    return {"Average fill USD":gross / quantity, "Quantity":quantity, "Fee USD":gross * fee_pct / 100,
            "Spread and depth cost USD":cost, "Total cost vs midpoint USD":cost + gross * fee_pct / 100}


@st.cache_data(ttl=30, show_spinner=False)
def candles(market, asset):
    if market == "Crypto":
        data = spot("OHLC", pair=asset, interval=5)
        rows = next(v for k, v in data.items() if k != "last")
        frame = pd.DataFrame(rows, columns=["time","Open","High","Low","Close","vwap","Volume","trades"])
        frame.index = pd.to_datetime(frame.pop("time"), unit="s", utc=True)
    else:
        import yfinance as yf
        frame = yf.Ticker(asset).history(period="5d", interval="5m", prepost=False, auto_adjust=False, timeout=10)
        if frame.empty:
            raise ValueError("No regular-session bars returned.")
        frame.index = frame.index.tz_convert("UTC")
    frame = frame[["Open","High","Low","Close","Volume"]].apply(pd.to_numeric, errors="coerce").dropna()
    now = pd.Timestamp.now(tz="UTC")
    return frame.loc[(frame.index + pd.Timedelta(minutes=5) <= now) & frame.Close.gt(0)].sort_index()
