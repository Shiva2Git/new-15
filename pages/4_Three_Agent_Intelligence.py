import pandas as pd
import streamlit as st
from datetime import datetime
from zoneinfo import ZoneInfo

from database import get_agent_results, get_agent_alerts, get_watchlist
from agent_coordinator import run_three_agents

IST = ZoneInfo("Asia/Kolkata")
st.set_page_config(page_title="Three-Agent Intelligence", page_icon="🧠", layout="wide")
st.title("🧠 Three-Agent Stock Intelligence")
st.caption("Runs only on today's existing opening-momentum watchlist · five-minute entry analysis · Telegram alerts · alert-only")

today = datetime.now(IST).date()
stocks = get_watchlist(today.isoformat())
st.metric("Stocks passed from opening scanner", len(stocks))
if not stocks:
    st.info("Today's 9:15–9:30 momentum scan has not saved any qualifying stocks yet. This page does not create or change the scanner watchlist.")
else:
    with st.expander("Today's scanner-selected stocks"):
        st.dataframe(pd.DataFrame([dict(x) for x in stocks])[["symbol", "company", "close", "gain_pct", "volume"]], use_container_width=True, hide_index=True)

    if st.button("Run agents now", type="primary"):
        with st.spinner("Running news, volume/order-flow and five-minute entry analysis..."):
            outcome = run_three_agents()
        st.success(f"Checked {outcome.get('checked', 0)} stocks · sent {outcome.get('alerts', 0)} new alerts.")
        if outcome.get("message"):
            st.info(outcome["message"])

results = get_agent_results(today.isoformat())
if results:
    st.subheader("Combined agent decisions")
    table = []
    for x in results:
        table.append({
            "Symbol": x["symbol"], "Decision": x["decision"],
            "Confidence (research score)": x["confidence"],
            "News": x["news"].get("sentiment", "UNKNOWN"),
            "Relative 5m volume": x["volume"].get("relative_volume", 0),
            "Order-book": x["volume"].get("orderbook", {}).get("pressure", "UNAVAILABLE"),
            "Entry state": x["entry"].get("status", "WAITING"),
            "Updated": x["updated_at"],
        })
    st.dataframe(pd.DataFrame(table), use_container_width=True, hide_index=True)

    for x in results:
        with st.expander(f"{x['symbol']} · {x['decision']} · score {x['confidence']:.1f}/100"):
            left, right = st.columns(2)
            with left:
                st.markdown("**Agent 1 · News intelligence**")
                st.write("Sentiment:", x["news"].get("sentiment", "UNKNOWN"))
                for h in x["news"].get("headlines", []):
                    title = h.get("title", "")
                    url = h.get("url", "")
                    st.markdown(f"- [{title}]({url})" if url else f"- {title}")
                if x["news"].get("error"):
                    st.caption(x["news"]["error"])
            with right:
                st.markdown("**Agent 2 · Volume & order flow**")
                st.json(x["volume"])
            st.markdown("**Agent 3 · Five-minute entry intelligence**")
            st.write(x["entry"].get("status", "WAITING"), "—", x["entry"].get("reason", ""))
            e = x["entry"]
            c1,c2,c3,c4 = st.columns(4)
            c1.metric("FVG low", f"₹{float(e.get('fvg_low') or 0):.2f}")
            c2.metric("FVG high", f"₹{float(e.get('fvg_high') or 0):.2f}")
            c3.metric("Invalidation", f"₹{float(e.get('stop_loss') or 0):.2f}")
            c4.metric("2R reference", f"₹{float(e.get('target_2r') or 0):.2f}")
else:
    st.info("No agent analysis saved for today. The scheduler analyses the existing watchlist every minute during market hours.")

st.subheader("Recent agent alerts")
alerts = get_agent_alerts(50)
if alerts:
    st.dataframe(pd.DataFrame([{
        "Symbol": x["symbol"], "Type": x["alert_type"], "Timeframe": x["timeframe"],
        "Candle": x["candle_time"], "Status": x["status"], "Error": x["error"],
        "Created": x["created_at"]
    } for x in alerts]), use_container_width=True, hide_index=True)
else:
    st.caption("No early setup or confirmed entry alerts recorded yet.")

st.caption("News keyword sentiment is a lightweight headline filter, not verified fundamental research. Market depth is aggregated displayed liquidity, not confirmed executions. Scores are heuristic and unvalidated. This dashboard never places orders.")
