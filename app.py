import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timezone

st.set_page_config(page_title="Robinhood Paper Trading Lab", page_icon="📈", layout="wide")

# PAPER-ONLY: This app never logs in to Robinhood and never sends brokerage orders.
DEFAULT_CASH = 100.0
STOCKS = ["SPY", "QQQ", "AAPL", "NVDA", "AMD", "TSLA"]
CRYPTOS = ["BTC-USD", "ETH-USD", "SOL-USD", "DOGE-USD"]

st.title("📈 Robinhood Paper Trading Lab")
st.caption("Free paper-trading prototype • Stocks, crypto & options • No brokerage connection")

st.warning(
    "SIMULATION ONLY. No real orders are sent to Robinhood. Market data from Yahoo Finance "
    "may be delayed, incomplete, rate-limited, or unavailable. This is an educational prototype, "
    "not a recommendation to trade."
)

if "cash" not in st.session_state:
    st.session_state.cash = DEFAULT_CASH
if "positions" not in st.session_state:
    st.session_state.positions = {}
if "trades" not in st.session_state:
    st.session_state.trades = []
if "starting_cash" not in st.session_state:
    st.session_state.starting_cash = DEFAULT_CASH

def get_bars(symbol, period="5d", interval="5m"):
    try:
        df = yf.download(symbol, period=period, interval=interval, auto_adjust=True,
                         progress=False, prepost=False, threads=False)
        if df is None or df.empty:
            return pd.DataFrame()
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df.rename(columns=str.title)
        needed = ["Open", "High", "Low", "Close", "Volume"]
        if not all(c in df.columns for c in needed):
            return pd.DataFrame()
        return df[needed].dropna()
    except Exception:
        return pd.DataFrame()

def add_indicators(df):
    out = df.copy()
    out["EMA9"] = out["Close"].ewm(span=9, adjust=False).mean()
    out["EMA21"] = out["Close"].ewm(span=21, adjust=False).mean()
    delta = out["Close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    out["RSI"] = 100 - (100 / (1 + rs))
    return out

def signal_for(df):
    if len(df) < 30:
        return "WAIT", "Not enough intraday bars"
    x = add_indicators(df).dropna()
    if len(x) < 3:
        return "WAIT", "Indicators unavailable"
    prev, last = x.iloc[-2], x.iloc[-1]
    crossed_up = prev["EMA9"] <= prev["EMA21"] and last["EMA9"] > last["EMA21"]
    crossed_down = prev["EMA9"] >= prev["EMA21"] and last["EMA9"] < last["EMA21"]
    if crossed_up and 45 <= last["RSI"] <= 70:
        return "BUY", "EMA 9 crossed above EMA 21; RSI confirms momentum"
    if crossed_down or last["RSI"] >= 76:
        return "SELL", "Bearish EMA cross or overbought RSI"
    return "HOLD", "No fresh entry signal"

def record_trade(asset, action, qty, price, note):
    st.session_state.trades.append({
        "time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "asset": asset, "action": action, "quantity": float(qty),
        "price": float(price), "value": float(qty * price), "note": note
    })

def mark_to_market(quotes):
    value = st.session_state.cash
    for sym, pos in st.session_state.positions.items():
        px = quotes.get(sym)
        if px is not None:
            value += pos["qty"] * px
        else:
            value += pos["qty"] * pos["avg"]
    return value

st.sidebar.header("Bot controls")
risk_pct = st.sidebar.slider("Max position size (% of equity)", 5, 30, 20, 5)
stop_pct = st.sidebar.slider("Stop loss (%)", 1.0, 5.0, 2.0, 0.5)
target_pct = st.sidebar.slider("Take profit (%)", 1.0, 10.0, 3.0, 0.5)
auto_sim = st.sidebar.toggle("Auto-simulate stock/crypto signals", value=False)
st.sidebar.caption("Auto-simulation only runs when you click Refresh / Scan. It never places live trades.")
refresh = st.sidebar.button("🔄 Refresh / Scan markets", type="primary")
reset = st.sidebar.button("Reset paper account")
if reset:
    st.session_state.cash = DEFAULT_CASH
    st.session_state.positions = {}
    st.session_state.trades = []
    st.rerun()

if refresh:
    st.session_state.last_scan = datetime.now(timezone.utc).isoformat()

symbols = STOCKS + CRYPTOS
quotes, scans = {}, []
with st.spinner("Fetching free intraday market data…"):
    for sym in symbols:
        bars = get_bars(sym)
        if bars.empty:
            scans.append({"Symbol": sym, "Market": "Crypto" if sym in CRYPTOS else "Stock",
                          "Price": None, "RSI": None, "Signal": "DATA UNAVAILABLE",
                          "Reason": "No intraday data returned"})
            continue
        ind = add_indicators(bars).dropna()
        px = float(ind["Close"].iloc[-1])
        quotes[sym] = px
        sig, why = signal_for(bars)
        scans.append({"Symbol": sym, "Market": "Crypto" if sym in CRYPTOS else "Stock",
                      "Price": px, "RSI": round(float(ind["RSI"].iloc[-1]), 1),
                      "Signal": sig, "Reason": why})

# Apply protective exits and optional signal entries only on explicit refresh.
if refresh:
    for sym, pos in list(st.session_state.positions.items()):
        px = quotes.get(sym)
        if px is None:
            continue
        change = (px / pos["avg"] - 1) * 100
        if change <= -stop_pct or change >= target_pct:
            qty = pos["qty"]
            st.session_state.cash += qty * px
            record_trade(sym, "SELL", qty, px, "Stop-loss" if change <= -stop_pct else "Take-profit")
            del st.session_state.positions[sym]

    if auto_sim:
        for row in scans:
            sym = row["Symbol"]
            if row["Signal"] != "BUY" or sym not in quotes or sym in st.session_state.positions:
                continue
            equity = mark_to_market(quotes)
            budget = min(st.session_state.cash, equity * risk_pct / 100)
            qty = round(budget / quotes[sym], 6)
            if qty > 0 and qty * quotes[sym] <= st.session_state.cash:
                cost = qty * quotes[sym]
                st.session_state.cash -= cost
                st.session_state.positions[sym] = {"qty": qty, "avg": quotes[sym], "asset_type": "Crypto" if sym in CRYPTOS else "Stock"}
                record_trade(sym, "BUY", qty, quotes[sym], "EMA/RSI entry signal")

equity = mark_to_market(quotes)
pnl = equity - st.session_state.starting_cash
c1, c2, c3, c4 = st.columns(4)
c1.metric("Paper equity", f"${equity:,.2f}", f"{pnl:+.2f}")
c2.metric("Cash available", f"${st.session_state.cash:,.2f}")
c3.metric("Open positions", str(len(st.session_state.positions)))
c4.metric("Closed / recorded trades", str(len(st.session_state.trades)))

st.subheader("Market scanner")
st.caption("5-minute bars • EMA 9/21 crossover + RSI(14). Signals are educational and can be noisy.")
scan_df = pd.DataFrame(scans)
st.dataframe(scan_df, use_container_width=True, hide_index=True)

st.subheader("Open paper positions")
if st.session_state.positions:
    pos_rows = []
    for sym, pos in st.session_state.positions.items():
        px = quotes.get(sym, pos["avg"])
        pos_rows.append({"Symbol": sym, "Type": pos["asset_type"], "Quantity": pos["qty"],
                         "Entry": pos["avg"], "Last": px,
                         "Unrealized P/L": (px - pos["avg"]) * pos["qty"]})
    st.dataframe(pd.DataFrame(pos_rows), use_container_width=True, hide_index=True)
else:
    st.info("No open positions. Turn on auto-simulation and click Refresh / Scan, or use the manual simulator below.")

st.subheader("Manual paper order")
left, right = st.columns(2)
with left:
    manual_symbol = st.selectbox("Stock / crypto symbol", STOCKS + CRYPTOS)
    manual_action = st.radio("Action", ["BUY", "SELL"], horizontal=True)
    manual_qty = st.number_input("Quantity (fractional allowed)", min_value=0.000001, value=0.01, format="%.6f")
with right:
    manual_price = quotes.get(manual_symbol)
    if manual_price is None:
        st.caption("Current quote unavailable; refresh before submitting.")
    else:
        st.metric("Latest retrieved price", f"${manual_price:,.4f}")
    st.caption(f"Available paper cash: ${st.session_state.cash:,.2f}")
if st.button("Submit simulated order"):
    px = quotes.get(manual_symbol)
    if px is None:
        st.error("No quote available. Click Refresh / Scan first.")
    elif manual_action == "BUY":
        cost = manual_qty * px
        if cost > st.session_state.cash:
            st.error("Insufficient paper cash.")
        else:
            st.session_state.cash -= cost
            old = st.session_state.positions.get(manual_symbol, {"qty": 0.0, "avg": 0.0, "asset_type": "Crypto" if manual_symbol in CRYPTOS else "Stock"})
            new_qty = old["qty"] + manual_qty
            old["avg"] = ((old["qty"] * old["avg"]) + cost) / new_qty
            old["qty"] = new_qty
            st.session_state.positions[manual_symbol] = old
            record_trade(manual_symbol, "BUY", manual_qty, px, "Manual paper order")
            st.success("Simulated buy recorded.")
            st.rerun()
    else:
        pos = st.session_state.positions.get(manual_symbol)
        if not pos or manual_qty > pos["qty"]:
            st.error("You do not have enough of this asset in the paper account.")
        else:
            st.session_state.cash += manual_qty * px
            pos["qty"] -= manual_qty
            record_trade(manual_symbol, "SELL", manual_qty, px, "Manual paper order")
            if pos["qty"] <= 1e-8:
                del st.session_state.positions[manual_symbol]
            st.success("Simulated sell recorded.")
            st.rerun()

st.subheader("Options paper scanner")
st.caption("Options data availability varies. This scanner only displays contracts; it does not execute options orders.")
underlying = st.selectbox("Options underlying", ["SPY", "QQQ", "AAPL", "NVDA", "AMD", "TSLA"])
if st.button("Load near-the-money option contracts"):
    try:
        tk = yf.Ticker(underlying)
        expiries = list(tk.options)
        if not expiries:
            st.warning("No option expirations returned by the data provider.")
        else:
            exp = expiries[0]
            chain = tk.option_chain(exp)
            spot_df = get_bars(underlying)
            spot = float(spot_df["Close"].iloc[-1]) if not spot_df.empty else None
            if spot is None:
                st.warning("Could not retrieve underlying price.")
            else:
                calls = chain.calls.copy()
                puts = chain.puts.copy()
                calls["Type"] = "CALL"
                puts["Type"] = "PUT"
                opts = pd.concat([calls, puts], ignore_index=True)
                opts["Mid"] = (opts["bid"].fillna(0) + opts["ask"].fillna(0)) / 2
                opts["Distance %"] = (opts["strike"] / spot - 1).abs() * 100
                opts["Estimated contract cost"] = opts["Mid"] * 100
                opts = opts.sort_values("Distance %").head(12)
                st.write(f"Underlying: ${spot:.2f} • Expiration: {exp}")
                st.dataframe(opts[["Type", "contractSymbol", "strike", "bid", "ask", "Mid",
                                   "Estimated contract cost", "openInterest", "impliedVolatility"]],
                             use_container_width=True, hide_index=True)
                st.info("One standard options contract generally represents 100 shares. A $100 account may not be able to afford even one contract; never assume a quoted midpoint is an executable fill.")
    except Exception as e:
        st.error(f"Options data could not be loaded: {e}")

st.subheader("Trade history")
if st.session_state.trades:
    hist = pd.DataFrame(st.session_state.trades)
    st.dataframe(hist.iloc[::-1], use_container_width=True, hide_index=True)
    st.download_button("Download trade history CSV", hist.to_csv(index=False), "paper_trades.csv", "text/csv")
else:
    st.info("No simulated trades yet.")

st.divider()
st.caption("Strategy notes: long-only EMA crossover with RSI filter; 5-minute candles; no shorting, leverage, margin, or live order routing. Backtest and paper results do not predict future performance.")
