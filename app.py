import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timezone, date

st.set_page_config(page_title="Robinhood Paper Trading Lab V2", page_icon="📈", layout="wide")
DEFAULT_CASH = 100.0
STOCKS = ["SPY", "QQQ", "AAPL", "NVDA", "AMD", "TSLA"]
CRYPTOS = ["BTC-USD", "ETH-USD", "SOL-USD", "DOGE-USD"]

st.title("📈 Robinhood Paper Trading Lab — Version 2")
st.caption("Paper-only simulator • Stocks, crypto & hypothetical options • No brokerage connection")
st.warning("SIMULATION ONLY. This app does not connect to Robinhood or send real orders. Yahoo Finance data may be delayed, incomplete, rate-limited, or unavailable. Simulated results do not predict real trading results.")

# In-memory session account: a Streamlit server/session restart may clear it.
for key, value in {"cash": DEFAULT_CASH, "positions": {}, "options_positions": {}, "trades": [], "starting_cash": DEFAULT_CASH, "daily_start_equity": DEFAULT_CASH, "daily_date": str(date.today()), "scan_quotes": {}, "scan_rows": [], "option_contracts": []}.items():
    if key not in st.session_state:
        st.session_state[key] = value


def get_bars(symbol, period="5d", interval="5m"):
    try:
        df = yf.download(symbol, period=period, interval=interval, auto_adjust=True, progress=False, prepost=False, threads=False)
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
        return "WAIT", "Not enough intraday bars", None
    x = add_indicators(df).dropna()
    if len(x) < 3:
        return "WAIT", "Indicators unavailable", None
    prev, last = x.iloc[-2], x.iloc[-1]
    bullish = last.EMA9 > last.EMA21 and 45 <= last.RSI <= 70 and last.Close >= last.EMA9
    bearish = last.EMA9 < last.EMA21 or last.RSI >= 76
    if bullish:
        return "BUY", "Uptrend + RSI momentum + price above EMA 9", float(last.RSI)
    if bearish:
        return "SELL", "Trend weakened or RSI is very high", float(last.RSI)
    return "HOLD", "No qualifying trend setup", float(last.RSI)


def record_trade(asset, action, qty, price, note, category="Stock/Crypto"):
    st.session_state.trades.append({"time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "category": category, "asset": asset, "action": action, "quantity": float(qty), "price": float(price), "value": float(qty * price), "note": note})


def equity_value(quotes=None):
    quotes = quotes or {}
    total = float(st.session_state.cash)
    for sym, pos in st.session_state.positions.items():
        total += pos["qty"] * quotes.get(sym, pos["avg"])
    for key, pos in st.session_state.options_positions.items():
        total += pos["contracts"] * 100 * quotes.get(key, pos["mark"])
    return total


def realized_today():
    today = date.today().isoformat()
    buys = {}
    realized = 0.0
    for tr in st.session_state.trades:
        if tr["category"] == "Option":
            continue
        asset = tr["asset"]
        if tr["action"] == "BUY":
            buys[asset] = buys.get(asset, 0.0) + tr["value"]
        elif tr["action"] == "SELL":
            cost_basis = buys.get(asset, 0.0)
            realized += tr["value"] - min(cost_basis, tr["value"])
            buys[asset] = max(0.0, cost_basis - tr["value"])
    # Daily loss guard uses account equity change since the first scan/session day as a conservative proxy.
    return realized


st.sidebar.header("Risk & bot controls")
risk_pct = st.sidebar.slider("Max position size (% of equity)", 5, 30, 15, 5)
stop_pct = st.sidebar.slider("Stop loss (%)", 1.0, 5.0, 2.0, 0.5)
target_pct = st.sidebar.slider("Take profit (%)", 1.0, 10.0, 3.0, 0.5)
max_positions = st.sidebar.slider("Maximum open stock/crypto positions", 1, 6, 3)
daily_loss_pct = st.sidebar.slider("Daily loss limit (% of starting daily equity)", 1.0, 10.0, 3.0, 0.5)
auto_sim = st.sidebar.toggle("Auto-simulate stock/crypto signals", value=False)
st.sidebar.caption("The bot only scans and simulates when you press Refresh / Scan. It never places live trades.")
refresh = st.sidebar.button("🔄 Refresh / Scan markets", type="primary")
reset = st.sidebar.button("Reset paper account")
if reset:
    for key, value in {"cash": DEFAULT_CASH, "positions": {}, "options_positions": {}, "trades": [], "starting_cash": DEFAULT_CASH, "daily_start_equity": DEFAULT_CASH, "daily_date": str(date.today()), "scan_quotes": {}, "scan_rows": [], "option_contracts": []}.items():
        st.session_state[key] = value
    st.rerun()

if st.session_state.daily_date != str(date.today()):
    st.session_state.daily_date = str(date.today())
    st.session_state.daily_start_equity = equity_value(st.session_state.scan_quotes)

if refresh:
    quotes, scans = {}, []
    with st.spinner("Scanning free intraday market data…"):
        for sym in STOCKS + CRYPTOS:
            bars = get_bars(sym)
            if bars.empty:
                scans.append({"Symbol": sym, "Market": "Crypto" if sym in CRYPTOS else "Stock/ETF", "Price": None, "RSI": None, "Signal": "DATA UNAVAILABLE", "Reason": "No intraday data returned"})
                continue
            ind = add_indicators(bars).dropna()
            if ind.empty:
                continue
            px = float(ind.Close.iloc[-1])
            sig, why, rsi = signal_for(bars)
            quotes[sym] = px
            scans.append({"Symbol": sym, "Market": "Crypto" if sym in CRYPTOS else "Stock/ETF", "Price": px, "RSI": round(rsi, 1) if rsi is not None else None, "Signal": sig, "Reason": why})
    st.session_state.scan_quotes = quotes
    st.session_state.scan_rows = scans
    current_equity = equity_value(quotes)
    loss_limit_cash = st.session_state.daily_start_equity * daily_loss_pct / 100
    daily_drawdown = st.session_state.daily_start_equity - current_equity
    trading_locked = daily_drawdown >= loss_limit_cash

    # Automatic protective exits and bearish-signal exits.
    signal_map = {r["Symbol"]: r["Signal"] for r in scans}
    for sym, pos in list(st.session_state.positions.items()):
        px = quotes.get(sym)
        if px is None:
            continue
        change = (px / pos["avg"] - 1) * 100
        reason = "Stop-loss" if change <= -stop_pct else "Take-profit" if change >= target_pct else "Bearish signal" if signal_map.get(sym) == "SELL" else None
        if reason:
            qty = pos["qty"]
            st.session_state.cash += qty * px
            record_trade(sym, "SELL", qty, px, reason)
            del st.session_state.positions[sym]

    # More flexible trend-following entries, constrained by daily loss and position caps.
    if auto_sim and not trading_locked:
        for row in scans:
            sym = row["Symbol"]
            if row["Signal"] != "BUY" or sym not in quotes or sym in st.session_state.positions:
                continue
            if len(st.session_state.positions) >= max_positions:
                break
            eq = equity_value(quotes)
            budget = min(st.session_state.cash, eq * risk_pct / 100)
            qty = round(budget / quotes[sym], 6) if quotes[sym] > 0 else 0
            if qty > 0 and qty * quotes[sym] <= st.session_state.cash:
                cost = qty * quotes[sym]
                st.session_state.cash -= cost
                st.session_state.positions[sym] = {"qty": qty, "avg": quotes[sym], "asset_type": "Crypto" if sym in CRYPTOS else "Stock/ETF"}
                record_trade(sym, "BUY", qty, quotes[sym], "V2 trend + RSI entry")

quotes = st.session_state.scan_quotes
scans = st.session_state.scan_rows
equity = equity_value(quotes)
change_total = equity - st.session_state.starting_cash
unrealized = sum((quotes.get(s, p["avg"]) - p["avg"]) * p["qty"] for s, p in st.session_state.positions.items())
loss_limit_cash = st.session_state.daily_start_equity * daily_loss_pct / 100
daily_drawdown = max(0.0, st.session_state.daily_start_equity - equity)
locked = daily_drawdown >= loss_limit_cash

c1, c2, c3, c4 = st.columns(4)
c1.metric("Paper equity", f"${equity:,.2f}", f"{change_total:+.2f} since reset")
c2.metric("Cash available", f"${st.session_state.cash:,.2f}")
c3.metric("Open positions", str(len(st.session_state.positions) + len(st.session_state.options_positions)))
c4.metric("Unrealized stock/crypto P&L", f"${unrealized:+.2f}")
if locked:
    st.error(f"Daily loss guard active: estimated drawdown ${daily_drawdown:.2f} has reached the ${loss_limit_cash:.2f} limit. Automatic new entries are paused until the next day or account reset.")
else:
    st.caption(f"Daily loss guard: ${daily_drawdown:.2f} of ${loss_limit_cash:.2f} limit used. Position cap: {max_positions}.")

st.subheader("Market scanner")
st.caption("5-minute bars • V2 trend setup: EMA 9 above EMA 21, RSI 45–70, and price above EMA 9. These are educational signals, not forecasts.")
if scans:
    st.dataframe(pd.DataFrame(scans), use_container_width=True, hide_index=True)
else:
    st.info("Press Refresh / Scan markets to load quotes and signals.")

st.subheader("Open stock / crypto positions")
if st.session_state.positions:
    rows = []
    for sym, pos in st.session_state.positions.items():
        px = quotes.get(sym, pos["avg"])
        rows.append({"Symbol": sym, "Type": pos["asset_type"], "Quantity": pos["qty"], "Entry": pos["avg"], "Last": px, "Unrealized P/L": (px - pos["avg"]) * pos["qty"], "Return %": (px / pos["avg"] - 1) * 100})
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
else:
    st.info("No open stock or crypto positions yet.")

st.subheader("Manual stock / crypto paper order")
left, right = st.columns(2)
with left:
    manual_symbol = st.selectbox("Symbol", STOCKS + CRYPTOS)
    manual_action = st.radio("Action", ["BUY", "SELL"], horizontal=True)
    manual_qty = st.number_input("Quantity (fractional allowed)", min_value=0.000001, value=0.01, format="%.6f")
with right:
    px = quotes.get(manual_symbol)
    if px is not None:
        st.metric("Latest retrieved price", f"${px:,.4f}")
    else:
        st.caption("Quote unavailable. Refresh / Scan first.")
    st.caption(f"Paper cash: ${st.session_state.cash:,.2f}")
if st.button("Submit simulated stock / crypto order"):
    px = quotes.get(manual_symbol)
    if px is None:
        st.error("No quote available. Click Refresh / Scan first.")
    elif manual_action == "BUY":
        cost = manual_qty * px
        if locked:
            st.error("Daily loss guard is active; new buys are paused.")
        elif manual_symbol not in st.session_state.positions and len(st.session_state.positions) >= max_positions:
            st.error("Maximum open position limit reached.")
        elif cost > st.session_state.cash:
            st.error("Insufficient paper cash.")
        else:
            old = st.session_state.positions.get(manual_symbol, {"qty": 0.0, "avg": 0.0, "asset_type": "Crypto" if manual_symbol in CRYPTOS else "Stock/ETF"})
            new_qty = old["qty"] + manual_qty
            old["avg"] = ((old["qty"] * old["avg"]) + cost) / new_qty
            old["qty"] = new_qty
            st.session_state.positions[manual_symbol] = old
            st.session_state.cash -= cost
            record_trade(manual_symbol, "BUY", manual_qty, px, "Manual paper order")
            st.success("Simulated buy recorded.")
            st.rerun()
    else:
        pos = st.session_state.positions.get(manual_symbol)
        if not pos or manual_qty > pos["qty"]:
            st.error("Not enough of this asset in the paper account.")
        else:
            st.session_state.cash += manual_qty * px
            pos["qty"] -= manual_qty
            record_trade(manual_symbol, "SELL", manual_qty, px, "Manual paper order")
            if pos["qty"] <= 1e-8:
                del st.session_state.positions[manual_symbol]
            st.success("Simulated sell recorded.")
            st.rerun()

st.subheader("Hypothetical options simulator")
st.caption("Options are simulated separately using an estimated option premium × 100 multiplier. No contracts are sent to a broker; free option quotes may be stale or unavailable.")
underlying = st.selectbox("Options underlying", STOCKS)
if st.button("Load option contracts"):
    try:
        tk = yf.Ticker(underlying)
        expiries = list(tk.options)
        if not expiries:
            st.warning("No expirations returned by the data provider.")
        else:
            expiry = expiries[0]
            chain = tk.option_chain(expiry)
            spot_bars = get_bars(underlying)
            spot = float(spot_bars.Close.iloc[-1]) if not spot_bars.empty else None
            if spot is None:
                st.warning("Could not retrieve underlying price.")
            else:
                calls, puts = chain.calls.copy(), chain.puts.copy()
                calls["Type"], puts["Type"] = "CALL", "PUT"
                opts = pd.concat([calls, puts], ignore_index=True)
                opts["Mid"] = (opts["bid"].fillna(0) + opts["ask"].fillna(0)) / 2
                opts = opts[(opts["bid"] > 0) & (opts["ask"] > 0) & (opts["Mid"] > 0)]
                opts["Distance %"] = (opts["strike"] / spot - 1).abs() * 100
                opts = opts.sort_values("Distance %").head(20)
                st.session_state.option_contracts = [{"label": f"{r.Type} {underlying} ${r.strike:g} exp {expiry} | mid ${r.Mid:.2f}", "symbol": str(r.contractSymbol), "type": str(r.Type), "strike": float(r.strike), "expiry": expiry, "mid": float(r.Mid)} for r in opts.itertuples()]
    except Exception as exc:
        st.error(f"Could not load options: {exc}")
if st.session_state.option_contracts:
    labels = [x["label"] for x in st.session_state.option_contracts]
    chosen_label = st.selectbox("Choose hypothetical contract", labels)
    chosen = next(x for x in st.session_state.option_contracts if x["label"] == chosen_label)
    contracts = st.number_input("Number of contracts (whole contracts)", min_value=1, max_value=5, value=1, step=1)
    st.write(f"Estimated debit: **${chosen['mid'] * 100 * contracts:,.2f}**. This is a quote-based estimate, not a guaranteed fill.")
    if st.button("Buy hypothetical option (paper only)"):
        debit = chosen["mid"] * 100 * contracts
        if locked:
            st.error("Daily loss guard is active; new buys are paused.")
        elif debit > st.session_state.cash:
            st.error("Insufficient paper cash. A standard contract may exceed the $100 virtual account.")
        else:
            key = chosen["symbol"]
            st.session_state.cash -= debit
            st.session_state.options_positions[key] = {"contracts": contracts, "mark": chosen["mid"], "cost": debit, "details": chosen}
            record_trade(key, "BUY", contracts, chosen["mid"] * 100, "Hypothetical option purchase; premium × 100", "Option")
            st.success("Hypothetical option position opened.")
            st.rerun()

if st.session_state.options_positions:
    st.markdown("**Open hypothetical options**")
    opt_rows = []
    for key, pos in st.session_state.options_positions.items():
        opt_rows.append({"Contract": key, "Contracts": pos["contracts"], "Entry premium": pos["mark"], "Estimated cost": pos["cost"], "Note": "Mark held at entry until manually closed"})
    st.dataframe(pd.DataFrame(opt_rows), use_container_width=True, hide_index=True)
    close_key = st.selectbox("Option position to close", list(st.session_state.options_positions.keys()))
    if st.button("Close selected hypothetical option at entry mark"):
        pos = st.session_state.options_positions.pop(close_key)
        proceeds = pos["contracts"] * pos["mark"] * 100
        st.session_state.cash += proceeds
        record_trade(close_key, "SELL", pos["contracts"], pos["mark"] * 100, "Closed at stored entry mark; no live mark refresh", "Option")
        st.success("Option position closed at stored entry mark. This does not model market movement.")
        st.rerun()

st.subheader("Performance & trade journal")
closed = [t for t in st.session_state.trades if t["action"] == "SELL"]
win_count = sum(1 for t in closed if "Take-profit" in t["note"])
win_rate = (win_count / len(closed) * 100) if closed else 0.0
p1, p2, p3 = st.columns(3)
p1.metric("Recorded sell transactions", len(closed))
p2.metric("Take-profit share of sells", f"{win_rate:.1f}%")
p3.metric("Total account change", f"${change_total:+.2f}")
if st.session_state.trades:
    hist = pd.DataFrame(st.session_state.trades)
    st.dataframe(hist.iloc[::-1], use_container_width=True, hide_index=True)
    st.download_button("Download trade journal CSV", hist.to_csv(index=False), "paper_trades_v2.csv", "text/csv")
else:
    st.info("No paper trades recorded yet. Your journal will appear here after simulated orders.")

st.divider()
st.caption("V2 limitations: long-only; no margin, leverage, shorting, live execution, broker connection, or validated strategy. Daily risk guard is an approximate session-level safeguard. Option positions are educational estimates and are not marked to market. I'm not a financial advisor; this is not a recommendation to trade.")
