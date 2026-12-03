"""Forward-only cohort scorecard. Public scanner signals shared across sessions."""
import math
import pandas as pd

COST = .003  # modeled combined fee and slippage per side


def observe(conn, boards, broad, now):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS research_stage(market TEXT, asset TEXT, stage TEXT, quote TEXT, PRIMARY KEY(market,asset));
    CREATE TABLE IF NOT EXISTS research_calls(id INTEGER PRIMARY KEY, market TEXT, asset TEXT, issued TEXT, reason TEXT,
      entry_time TEXT, entry REAL, bench_entry REAL, exit_time TEXT, exit REAL, bench_exit REAL);
    """)
    if broad.empty:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        for market, board in boards.items():
            benchmark = "SPY" if market == "Stock" else "bitcoin"
            ref = broad[(broad.Market == market) & (broad.Asset == benchmark)]
            if board.empty or ref.empty:
                continue
            anchor = ref.iloc[-1]
            ref_time = pd.to_datetime(anchor["Data date"], utc=True, errors="coerce")
            ref_price = float(anchor.Price or 0)
            if pd.isna(ref_time) or not math.isfinite(ref_price) or ref_price <= 0:
                continue
            previous = {a:(s,t) for a,s,t in conn.execute("SELECT asset,stage,quote FROM research_stage WHERE market=?", (market,))}
            for r in board.to_dict("records"):
                t = pd.to_datetime(r["Data date"], utc=True, errors="coerce")
                if pd.isna(t) or t > now or r["Stage"] == "Check data" or abs(t-ref_time)>pd.Timedelta(minutes=5):
                    continue
                asset, price, stage = r["Asset"], float(r["Price"]), r["Stage"]
                old, prior_time = previous.get(asset,(None,""))
                stamp = t.isoformat()
                if stamp <= prior_time:
                    continue
                conn.execute("UPDATE research_calls SET exit_time=?,exit=?,bench_exit=? WHERE market=? AND asset=? AND entry_time IS NOT NULL AND exit IS NULL AND julianday(?)>=julianday(entry_time)+7",
                             (stamp,price,ref_price,market,asset,stamp))
                conn.execute("UPDATE research_calls SET entry_time=?,entry=?,bench_entry=? WHERE market=? AND asset=? AND entry IS NULL AND issued<? AND issued<?",
                             (stamp,price,ref_price,market,asset,stamp,ref_time.isoformat()))
                if stage == "Review now" and old != stage:
                    reason = f"Week {r['7d %']:+.1f}%, month {r['30d %']:+.1f}%, benchmark lead {r['vs benchmark (pp)']:+.1f} pp"
                    conn.execute("INSERT INTO research_calls(market,asset,issued,reason) VALUES(?,?,?,?)",(market,asset,now.isoformat(),reason))
                conn.execute("INSERT OR REPLACE INTO research_stage VALUES(?,?,?,?)",(market,asset,stage,stamp))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def results(conn):
    df = pd.read_sql_query("SELECT * FROM research_calls ORDER BY id DESC",conn)
    for col in ["entry","exit","bench_entry","bench_exit"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["Net return %"] = 100*(df.exit / df.entry * (1-COST)/(1+COST)-1)
    df["Benchmark %"] = 100*(df.bench_exit / df.bench_entry * (1-COST)/(1+COST)-1)
    df["Excess pp"] = df["Net return %"] - df["Benchmark %"]
    return df
