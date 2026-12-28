import streamlit as st
import ccxt
import pandas as pd
import numpy as np
import streamlit as st
import ccxt
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timezone

st.set_page_config(page_title="MEXC Swing Agent", page_icon="📈", layout="wide")

SYMBOLS = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"]
TIMEFRAME = "4h"
CANDLE_LIMIT = 500
STARTING_BALANCE = 1000.0
RISK_PER_TRADE = 0.01
MAX_ALLOCATION = 0.95
FEE_RATE = 0.001
SLIPPAGE = 0.0005
ATR_MULTIPLIER = 2.0
REWARD_RISK = 2.0

if "cash" not in st.session_state:
    st.session_state.cash = STARTING_BALANCE
if "proposals" not in st.session_state:
    st.session_state.proposals = {}
if "positions" not in st.session_state:
    st.session_state.positions = {}
if "history" not in st.session_state:
    st.session_state.history = []
if "last_scan" not in st.session_state:
    st.session_state.last_scan = None
if "market_data" not in st.session_state:
    st.session_state.market_data = {}

def indicators(df):
    df = df.copy()
    close = df["close"]
    df["ema20"] = close.ewm(span=20, adjust=False).mean()
    df["ema50"] = close.ewm(span=50, adjust=False).mean()
    df["ema200"] = close.ewm(span=200, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    df["rsi"] = 100 - (100 / (1 + rs))
    df.loc[(avg_loss == 0) & (avg_gain > 0), "rsi"] = 100
    df.loc[(avg_loss == 0) & (avg_gain == 0), "rsi"] = 50

    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    df["macd"] = macd
    df["macd_signal"] = macd.ewm(span=9, adjust=False).mean()

    prev = close.shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev).abs(),
        (df["low"] - prev).abs()
    ], axis=1).max(axis=1)
    df["atr"] = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    return df

def create_trading_chart(df, symbol):
    fig = go.Figure()

    fig.add_trace(go.Candlestick(
        x=df["timestamp"],
        open=df["open"],
        high=df["high"],
        low=df["low"],
        close=df["close"],
        name="Candlestick"
    ))

    fig.add_trace(go.Scatter(
        x=df["timestamp"],
        y=df["ema20"],
        name="EMA 20",
        line=dict(width=1.5)
    ))

    fig.add_trace(go.Scatter(
        x=df["timestamp"],
        y=df["ema50"],
        name="EMA 50",
        line=dict(width=1.5)
    ))

    fig.add_trace(go.Scatter(
        x=df["timestamp"],
        y=df["ema200"],
        name="EMA 200",
        line=dict(width=1.5)
    ))

    fig.update_layout(
        title=f"{symbol} — 4H Swing Trading Chart",
        xaxis_title="Date",
        yaxis_title="Price (USDT)",
        template="plotly_dark",
        height=600,
        xaxis_rangeslider_visible=False,
        hovermode="x unified"
    )

    return fig

def scan_market(symbol):
    exchange = ccxt.mexc({"enableRateLimit": True, "timeout": 20000, "options": {"defaultType": "spot"}})
    candles = exchange.fetch_ohlcv(symbol, timeframe=TIMEFRAME, limit=CANDLE_LIMIT)
    if not candles or len(candles) < 220:
        raise ValueError(f"Not enough candles for {symbol}: received {len(candles) if candles else 0}")
    df = pd.DataFrame(candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    # Ignore the latest candle because it may still be forming.
    df = df.iloc[:-1].copy()
    df = indicators(df).dropna().reset_index(drop=True)
    row = df.iloc[-1]
    previous = df.iloc[-2]
    trend = row.close > row.ema200 and row.ema20 > row.ema50 and row.close > row.ema20
    momentum = 45 <= row.rsi <= 68 and row.macd > row.macd_signal
    signal = "BUY CANDIDATE" if trend and momentum else "HOLD"
    entry = float(row.close) * (1 + SLIPPAGE)
    stop = entry - ATR_MULTIPLIER * float(row.atr)
    target = entry + REWARD_RISK * (entry - stop)
    equity = float(st.session_state.cash)
    risk_budget = equity * RISK_PER_TRADE
    qty_risk = risk_budget / (entry - stop) if entry > stop else 0
    qty_cap = equity * MAX_ALLOCATION / (entry * (1 + FEE_RATE))
    qty = max(0.0, min(qty_risk, qty_cap))
    cost = qty * entry
    fee = cost * FEE_RATE
    affordable = cost + fee <= equity
    if not affordable:
        qty = 0.0
    return {
        "symbol": symbol, "signal": signal, "price": float(row.close),
        "rsi": float(row.rsi), "ema20": float(row.ema20),
        "ema50": float(row.ema50), "ema200": float(row.ema200),
        "macd_bullish": bool(row.macd > row.macd_signal),
        "atr": float(row.atr), "entry": entry, "stop": stop,
        "target": target, "quantity": qty, "notional": qty * entry,
        "risk": qty * (entry - stop), "candle_time": row.timestamp.isoformat()
    }

def approve_proposal(symbol):
    p = st.session_state.proposals.get(symbol)
    if not p or p["status"] != "PENDING":
        return
    if symbol in st.session_state.positions:
        p["status"] = "REJECTED"
        p["note"] = "A simulated position already exists for this market."
        return
    total_cost = p["notional"] * (1 + FEE_RATE)
    if total_cost > st.session_state.cash:
        p["status"] = "REJECTED"
        p["note"] = "Insufficient simulated cash."
        return
    st.session_state.cash -= total_cost
    st.session_state.positions[symbol] = {
        **p, "entry_fee": p["notional"] * FEE_RATE,
        "opened_at": datetime.now(timezone.utc).isoformat()
    }
    p["status"] = "APPROVED — SIMULATED"
    p["note"] = "Simulated position opened. No exchange order was sent."
    st.session_state.history.append({
        "time": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol, "action": "SIMULATED BUY",
        "price": p["entry"], "quantity": p["quantity"],
        "pnl": None, "details": "User approved"
    })

def reject_proposal(symbol):
    p = st.session_state.proposals.get(symbol)
    if p and p["status"] == "PENDING":
        p["status"] = "REJECTED"
        p["note"] = "Rejected by user."

def close_sim_position(symbol, current_price, reason="Manual simulated close"):
    pos = st.session_state.positions.get(symbol)
    if not pos:
        return
    sell_price = float(current_price) * (1 - SLIPPAGE)
    proceeds = pos["quantity"] * sell_price
    exit_fee = proceeds * FEE_RATE
    st.session_state.cash += proceeds - exit_fee
    pnl = proceeds - exit_fee - pos["notional"] - pos["entry_fee"]
    st.session_state.history.append({
        "time": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol, "action": "SIMULATED SELL",
        "price": sell_price, "quantity": pos["quantity"],
        "pnl": pnl, "details": reason
    })
    del st.session_state.positions[symbol]

st.title("📈 MEXC Semi-Automatic Swing Agent")
st.caption("Public MEXC market data • 4-hour swing analysis • simulated approvals only")

with st.sidebar:
    st.header("Risk settings")
    st.metric("Simulated cash", f"${st.session_state.cash:,.2f}")
    st.write(f"Risk per trade: **{RISK_PER_TRADE:.1%}**")
    st.write(f"Maximum allocation: **{MAX_ALLOCATION:.0%}**")
    st.write(f"Fee assumption: **{FEE_RATE:.2%} per side**")
    st.write(f"Slippage assumption: **{SLIPPAGE:.2%} per side**")
    st.warning("This build cannot place live orders. Approval only changes the local paper portfolio.")
    if st.button("Reset simulated account", type="secondary"):
        st.session_state.cash = STARTING_BALANCE
        st.session_state.proposals = {}
        st.session_state.positions = {}
        st.session_state.history = []
        st.session_state.market_data = {}
        st.session_state.last_scan = None
        st.rerun()

c1, c2, c3 = st.columns(3)
c1.metric("Starting simulated capital", f"${STARTING_BALANCE:,.2f}")
c2.metric("Open simulated positions", len(st.session_state.positions))
c3.metric("Pending approvals", sum(p["status"] == "PENDING" for p in st.session_state.proposals.values()))

st.subheader("📊 Live Market Charts")

selected_symbol = st.selectbox(
    "Select cryptocurrency",
    SYMBOLS,
    key="chart_market"
)

if st.button("🔄 Load Trading Chart"):
    try:
        exchange = ccxt.mexc({
            "enableRateLimit": True,
            "timeout": 20000,
            "options": {"defaultType": "spot"}
        })

        candles = exchange.fetch_ohlcv(
            selected_symbol,
            timeframe=TIMEFRAME,
            limit=CANDLE_LIMIT
        )

        chart_df = pd.DataFrame(
            candles,
            columns=[
                "timestamp", "open", "high",
                "low", "close", "volume"
            ]
        )

        chart_df["timestamp"] = pd.to_datetime(
            chart_df["timestamp"],
            unit="ms",
            utc=True
        )

        chart_df = indicators(chart_df).dropna()

        st.plotly_chart(
            create_trading_chart(chart_df, selected_symbol),
            use_container_width=True
        )

    except Exception as e:
        st.error(f"Chart loading failed: {e}")
st.subheader("1. Market scanner")
if st.button("🔄 Scan all markets", type="primary"):
    scan_results = {}
    errors = []
    progress = st.progress(0)
    for i, symbol in enumerate(SYMBOLS):
        try:
            result = scan_market(symbol)
            scan_results[symbol] = result
            if result["signal"] == "BUY CANDIDATE" and symbol not in st.session_state.positions:
                old = st.session_state.proposals.get(symbol)
                if not old or old.get("status") != "PENDING":
                    st.session_state.proposals[symbol] = {**result, "status": "PENDING", "note": "Awaiting your decision."}
        except Exception as e:
            errors.append(f"{symbol}: {e}")
        progress.progress((i + 1) / len(SYMBOLS))
    st.session_state.market_data = scan_results
    st.session_state.last_scan = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    if errors:
        for err in errors:
            st.error(err)
    st.success("Scan completed. Review signals and proposals below.")

if st.session_state.last_scan:
    st.caption(f"Last scan: {st.session_state.last_scan}")

if st.session_state.market_data:
    rows = []
    for sym, r in st.session_state.market_data.items():
        rows.append({
            "Market": sym, "Signal": r["signal"], "Last close": r["price"],
            "RSI": round(r["rsi"], 1), "MACD bullish": r["macd_bullish"],
            "EMA trend": "Bullish" if r["price"] > r["ema200"] and r["ema20"] > r["ema50"] else "Not confirmed"
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

st.subheader("2. Trade approval queue")
pending = [(s, p) for s, p in st.session_state.proposals.items() if p["status"] == "PENDING"]
if not pending:
    st.info("No pending proposals. Run a market scan to look for candidates.")
for symbol, p in pending:
    with st.container(border=True):
        st.markdown(f"### {symbol} — BUY candidate")
        a, b, c, d = st.columns(4)
        a.metric("Reference entry", f"${p['entry']:,.4f}")
        b.metric("Stop-loss", f"${p['stop']:,.4f}")
        c.metric("Take-profit", f"${p['target']:,.4f}")
        d.metric("Planned risk", f"${p['risk']:,.2f}")
        st.write(f"Quantity: **{p['quantity']:.8f}** | Approx. notional: **${p['notional']:.2f}** | RSI: **{p['rsi']:.1f}**")
        st.caption("Proposal uses the latest completed 4h candle. Price may change before any later execution.")
        x, y = st.columns(2)
        if x.button("✅ Approve simulated trade", key=f"approve_{symbol}", use_container_width=True):
            approve_proposal(symbol)
            st.rerun()
        if y.button("❌ Reject", key=f"reject_{symbol}", use_container_width=True):
            reject_proposal(symbol)
            st.rerun()

st.subheader("3. Proposal history")
if st.session_state.proposals:
    hist = []
    for sym, p in st.session_state.proposals.items():
        hist.append({"Market": sym, "Status": p["status"], "Entry": p["entry"], "Stop": p["stop"], "Target": p["target"], "Note": p.get("note", "")})
    st.dataframe(pd.DataFrame(hist), use_container_width=True, hide_index=True)
else:
    st.caption("No proposals generated yet.")

st.subheader("4. Open simulated positions")
if not st.session_state.positions:
    st.info("No open simulated positions.")
for symbol, pos in list(st.session_state.positions.items()):
    with st.container(border=True):
        st.markdown(f"**{symbol}**")
        st.write(f"Entry: ${pos['entry']:,.4f} | Stop: ${pos['stop']:,.4f} | Target: ${pos['target']:,.4f} | Quantity: {pos['quantity']:.8f}")
        market = st.session_state.market_data.get(symbol)
        if market:
            mark = market["price"]
            unrealized = pos["quantity"] * mark * (1 - SLIPPAGE) * (1 - FEE_RATE) - pos["notional"] - pos["entry_fee"]
            st.metric("Estimated unrealized P/L", f"${unrealized:,.2f}")
            if st.button(f"Close {symbol} (simulation)", key=f"close_{symbol}"):
                close_sim_position(symbol, mark)
                st.rerun()
        else:
            st.caption("Run another scan to refresh the indicative mark price.")

st.subheader("5. Simulated trade log")
if st.session_state.history:
    st.dataframe(pd.DataFrame(st.session_state.history), use_container_width=True, hide_index=True)
else:
    st.caption("No simulated trades yet.")

st.divider()
st.caption("Educational software. Not financial advice. No live trading, exchange credentials, or order endpoints are used in this version.")
