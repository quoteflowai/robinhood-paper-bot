import json
import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timezone, date
from supabase import create_client
st.set_page_config(page_title="Robinhood Paper Trading Lab V4", page_icon="📈", layout="wide")
@st.cache_resource
def get_supabase_client():
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)

try:
    supabase = get_supabase_client()
    st.session_state["supabase_connected"] = True
except Exception as e:
    supabase = None
    st.session_state["supabase_connected"] = False
    st.error("Supabase connection failed. Check Streamlit Secrets.")
DEFAULT_CASH = 100.0
STOCKS = ["SPY", "QQQ", "AAPL", "NVDA", "AMD", "TSLA"]
CRYPTOS = ["BTC-USD", "ETH-USD", "SOL-USD", "DOGE-USD"]

st.title("📈 Robinhood Paper Trading Lab — Version 4")
st.caption("Paper-only simulator • Stocks, crypto & market-chain and manual-quote hypothetical options • No brokerage connection")
st.warning("SIMULATION ONLY. This app does not connect to Robinhood or send real orders. Market data and option quotes may be delayed, incomplete, rate-limited, or unavailable. Simulated results do not predict real trading results.")

initial = {"cash": DEFAULT_CASH, "positions": {}, "options_positions": {}, "trades": [], "starting_cash": DEFAULT_CASH, "daily_start_equity": DEFAULT_CASH, "daily_date": str(date.today()), "scan_quotes": {}, "scan_rows": [], "option_contracts": [], "option_underlying": "AAPL", "option_expiry": None, "option_side": "CALL"}
for key, value in initial.items():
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
        cols = ["Open", "High", "Low", "Close", "Volume"]
        if not all(c in df.columns for c in cols):
            return pd.DataFrame()
        return df[cols].dropna()
    except Exception:
        return pd.DataFrame()


def add_indicators(df):
    out = df.copy()
    out["EMA9"] = out["Close"].ewm(span=9, adjust=False).mean()
    out["EMA21"] = out["Close"].ewm(span=21, adjust=False).mean()
    delta = out["Close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    out["RSI"] = 100 - (100 / (1 + rs))
    return out


def signal_for(df):
    if len(df) < 30:
        return "WAIT", "Not enough intraday bars", None
    x = add_indicators(df).dropna()
    if len(x) < 3:
        return "WAIT", "Indicators unavailable", None
    last = x.iloc[-1]
    bullish = last.EMA9 > last.EMA21 and 45 <= last.RSI <= 70 and last.Close >= last.EMA9
    bearish = last.EMA9 < last.EMA21 or last.RSI >= 76
    if bullish:
        return "BUY", "Uptrend + RSI momentum + price above EMA 9", float(last.RSI)
    if bearish:
        return "SELL", "Trend weakened or RSI is very high", float(last.RSI)
    return "HOLD", "No qualifying trend setup", float(last.RSI)


def record_trade(asset, action, qty, price, note, category="Stock/Crypto"):
    st.session_state.trades.append({"time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "category": category, "asset": asset, "action": action, "quantity": float(qty), "price_per_share_or_premium_x100": float(price), "value": float(qty * price), "note": note})


def equity_value(quotes=None):
    quotes = quotes or {}
    total = float(st.session_state.cash)
    for sym, pos in st.session_state.positions.items():
        total += pos["qty"] * quotes.get(sym, pos["avg"])
    for key, pos in st.session_state.options_positions.items():
        total += pos["contracts"] * 100 * pos.get("mark", pos["entry_premium"])
    return total


st.sidebar.header("Risk & bot controls")
risk_pct = st.sidebar.slider("Max position size (% of equity)", 5, 30, 15, 5)
stop_pct = st.sidebar.slider("Stop loss (%)", 1.0, 5.0, 2.0, 0.5)
target_pct = st.sidebar.slider("Take profit (%)", 1.0, 10.0, 3.0, 0.5)
max_positions = st.sidebar.slider("Maximum open stock/crypto positions", 1, 6, 3)
daily_loss_pct = st.sidebar.slider("Daily loss limit (% of starting daily equity)", 1.0, 10.0, 3.0, 0.5)
auto_sim = st.sidebar.toggle("Auto-simulate stock/crypto signals", value=False)
st.sidebar.caption("The bot scans and simulates only when you press Refresh / Scan. No live orders are sent.")
refresh = st.sidebar.button("🔄 Refresh / Scan markets", type="primary")
if st.sidebar.button("Reset paper account"):
    for key, value in initial.items():
        st.session_state[key] = value.copy() if isinstance(value, (dict, list)) else value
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
    eq_now = equity_value(quotes)
    locked_now = st.session_state.daily_start_equity - eq_now >= st.session_state.daily_start_equity * daily_loss_pct / 100
    signals = {r["Symbol"]: r["Signal"] for r in scans}
    for sym, pos in list(st.session_state.positions.items()):
        px = quotes.get(sym)
        if px is None:
            continue
        pct = (px / pos["avg"] - 1) * 100
        why = "Stop-loss" if pct <= -stop_pct else "Take-profit" if pct >= target_pct else "Bearish signal" if signals.get(sym) == "SELL" else None
        if why:
            qty = pos["qty"]
            st.session_state.cash += qty * px
            record_trade(sym, "SELL", qty, px, why)
            del st.session_state.positions[sym]
    if auto_sim and not locked_now:
        for row in scans:
            sym = row["Symbol"]
            if row["Signal"] != "BUY" or sym not in quotes or sym in st.session_state.positions:
                continue
            if len(st.session_state.positions) >= max_positions:
                break
            budget = min(st.session_state.cash, equity_value(quotes) * risk_pct / 100)
            qty = round(budget / quotes[sym], 6) if quotes[sym] > 0 else 0
            cost = qty * quotes[sym]
            if qty > 0 and cost <= st.session_state.cash:
                st.session_state.cash -= cost
                st.session_state.positions[sym] = {"qty": qty, "avg": quotes[sym], "asset_type": "Crypto" if sym in CRYPTOS else "Stock/ETF"}
                record_trade(sym, "BUY", qty, quotes[sym], "V3 trend + RSI entry")

quotes = st.session_state.scan_quotes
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
    st.error(f"Daily loss guard active: estimated drawdown ${daily_drawdown:.2f} reached the ${loss_limit_cash:.2f} limit. Automatic new entries are paused.")
else:
    st.caption(f"Daily loss guard: ${daily_drawdown:.2f} of ${loss_limit_cash:.2f} limit used. Stock/crypto position cap: {max_positions}.")

st.subheader("Market scanner")
st.caption("5-minute bars • EMA 9 / EMA 21 + RSI setup. Signals are educational indicators, not forecasts.")
if st.session_state.scan_rows:
    st.dataframe(pd.DataFrame(st.session_state.scan_rows), use_container_width=True, hide_index=True)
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
    manual_symbol = st.selectbox("Stock / crypto symbol", STOCKS + CRYPTOS)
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
        old = st.session_state.positions.get(manual_symbol, {"qty": 0.0, "avg": 0.0, "asset_type": "Crypto" if manual_symbol in CRYPTOS else "Stock/ETF"})
        if locked:
            st.error("Daily loss guard is active; new buys are paused.")
        elif manual_symbol not in st.session_state.positions and len(st.session_state.positions) >= max_positions:
            st.error("Maximum open stock/crypto position limit reached.")
        elif cost > st.session_state.cash:
            st.error("Insufficient paper cash.")
        else:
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

# Version 4 options paper simulator: market-chain attempt + always-available manual fallback
st.subheader("Options Paper Trading Simulator — Version 4")
st.caption("Paper-only. Try the market-data chain first; if the data provider does not return expirations or strikes, use the manual quote fallback. Never treat manually entered premiums as live quotes.")

tab_chain, tab_manual = st.tabs(["Market option chain", "Manual quote fallback"])

chain_contract = None
with tab_chain:
    st.write("**Attempt to retrieve an options chain**")
    chain_underlying = st.selectbox("Underlying for chain", STOCKS, key="v4_chain_underlying")
    if st.button("Load available expirations", key="v4_load_expirations"):
        try:
            chain_ticker = yf.Ticker(chain_underlying)
            expirations = list(chain_ticker.options or [])
            st.session_state["v4_expirations"] = expirations
            st.session_state["v4_expiry_underlying"] = chain_underlying
            if not expirations:
                st.warning("The data provider returned no expiration dates. Use the Manual quote fallback tab.")
        except Exception as exc:
            st.session_state["v4_expirations"] = []
            st.warning(f"Could not retrieve expirations ({exc}). Use the Manual quote fallback tab.")

    expirations = st.session_state.get("v4_expirations", [])
    if expirations and st.session_state.get("v4_expiry_underlying") == chain_underlying:
        chosen_expiry = st.selectbox("Expiration date", expirations, key="v4_chain_expiry")
        chain_side = st.radio("Option type", ["CALL", "PUT"], horizontal=True, key="v4_chain_side")
        if st.button("Load strikes and quotes", key="v4_load_chain"):
            try:
                chain_ticker = yf.Ticker(chain_underlying)
                option_chain = chain_ticker.option_chain(chosen_expiry)
                raw = option_chain.calls.copy() if chain_side == "CALL" else option_chain.puts.copy()
                for col in ["bid", "ask", "strike"]:
                    if col not in raw.columns:
                        raw[col] = np.nan
                raw["bid"] = pd.to_numeric(raw["bid"], errors="coerce")
                raw["ask"] = pd.to_numeric(raw["ask"], errors="coerce")
                raw["strike"] = pd.to_numeric(raw["strike"], errors="coerce")
                raw["mid"] = (raw["bid"] + raw["ask"]) / 2
                raw = raw[(raw["bid"] > 0) & (raw["ask"] > 0) & (raw["mid"] > 0)].copy()
                if raw.empty:
                    st.session_state["v4_chain_contracts"] = []
                    st.warning("No usable two-sided quotes were returned. Use the Manual quote fallback tab.")
                else:
                    raw = raw.sort_values("strike")
                    st.session_state["v4_chain_contracts"] = [
                        {"symbol": str(r.get("contractSymbol", "")), "type": chain_side,
                         "underlying": chain_underlying, "expiry": chosen_expiry,
                         "strike": float(r["strike"]), "bid": float(r["bid"]),
                         "ask": float(r["ask"]), "mid": float(r["mid"])}
                        for _, r in raw.iterrows()
                    ]
                    st.success(f"Loaded {len(st.session_state['v4_chain_contracts'])} contracts.")
            except Exception as exc:
                st.session_state["v4_chain_contracts"] = []
                st.warning(f"Could not retrieve strikes/quotes ({exc}). Use the Manual quote fallback tab.")

    loaded_chain = st.session_state.get("v4_chain_contracts", [])
    if loaded_chain:
        chain_labels = [
            f"{c['type']} {c['underlying']} ${c['strike']:.2f} exp {c['expiry']} | bid ${c['bid']:.2f} / ask ${c['ask']:.2f} / mid ${c['mid']:.2f}"
            for c in loaded_chain
        ]
        selected_chain_label = st.selectbox("Select a quoted contract", chain_labels, key="v4_selected_chain")
        chain_contract = loaded_chain[chain_labels.index(selected_chain_label)]
        chain_qty = st.number_input("Number of contracts", min_value=1, max_value=10, value=1, step=1, key="v4_chain_qty")
        chain_cost = chain_contract["mid"] * 100 * chain_qty
        st.write(f"Estimated debit at midpoint: **${chain_cost:,.2f}**")
        if st.button("Buy selected quoted option — PAPER ONLY", key="v4_buy_chain", type="primary"):
            if locked:
                st.error("Daily loss guard is active; new simulated buys are paused.")
            elif chain_cost > st.session_state.cash:
                st.error(f"Insufficient paper cash. Estimated cost ${chain_cost:,.2f}; available ${st.session_state.cash:,.2f}.")
            elif chain_contract["symbol"] in st.session_state.options_positions:
                st.error("This exact contract is already open.")
            else:
                pos = {**chain_contract, "contracts": int(chain_qty),
                       "entry_premium": chain_contract["mid"], "mark": chain_contract["mid"],
                       "cost": chain_cost, "opened_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "quote_source": "Yahoo Finance option-chain midpoint"}
                st.session_state.cash -= chain_cost
                st.session_state.options_positions[chain_contract["symbol"]] = pos
                record_trade(chain_contract["symbol"], "BUY", chain_qty, chain_contract["mid"] * 100,
                             "Paper option purchase; option-chain midpoint × 100", "Option")
                st.success("Simulated option purchase recorded.")
                st.rerun()

with tab_manual:
    st.info("Use this when the free data source has no option expirations/strikes. Enter a premium from a quote you obtain separately. This is a manual estimate, not a live market quote.")
    with st.form("v4_manual_option_form"):
        m1, m2 = st.columns(2)
        with m1:
            manual_underlying = st.selectbox("Underlying stock", STOCKS, key="v4_manual_underlying")
            manual_side = st.radio("Contract type", ["CALL", "PUT"], horizontal=True, key="v4_manual_side")
            manual_expiry = st.date_input("Expiration date", value=date.today(), min_value=date.today(), key="v4_manual_expiry")
        with m2:
            manual_strike = st.number_input("Strike price ($)", min_value=0.01, value=100.00, step=1.0, key="v4_manual_strike")
            manual_premium = st.number_input("Estimated premium per share ($)", min_value=0.01, value=0.50, step=0.05, key="v4_manual_premium")
            manual_qty = st.number_input("Number of contracts", min_value=1, max_value=10, value=1, step=1, key="v4_manual_qty")
        manual_submit = st.form_submit_button("Buy manual-quote option — PAPER ONLY", type="primary")
    manual_total = float(manual_premium) * 100 * int(manual_qty)
    st.write(f"Estimated debit: **${manual_total:,.2f}** ({manual_qty} × 100 × ${manual_premium:.2f})")
    st.caption("Manual-quote positions retain the entered premium as their mark until you manually close them. This does not fetch or update a market price.")
    if manual_submit:
        manual_symbol = f"MANUAL-{manual_underlying}-{manual_side}-{manual_expiry.isoformat()}-{manual_strike:.2f}"
        if locked:
            st.error("Daily loss guard is active; new simulated buys are paused.")
        elif manual_total > st.session_state.cash:
            st.error(f"Insufficient paper cash. Estimated cost ${manual_total:,.2f}; available ${st.session_state.cash:,.2f}.")
        elif manual_symbol in st.session_state.options_positions:
            st.error("This manually defined contract is already open. Close it before opening another.")
        else:
            manual_pos = {
                "symbol": manual_symbol, "type": manual_side, "underlying": manual_underlying,
                "expiry": manual_expiry.isoformat(), "strike": float(manual_strike),
                "bid": float(manual_premium), "ask": float(manual_premium),
                "mid": float(manual_premium), "contracts": int(manual_qty),
                "entry_premium": float(manual_premium), "mark": float(manual_premium),
                "cost": manual_total, "opened_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "quote_source": "User-entered estimate"
            }
            st.session_state.cash -= manual_total
            st.session_state.options_positions[manual_symbol] = manual_pos
            record_trade(manual_symbol, "BUY", manual_qty, float(manual_premium) * 100,
                         "Manual-premium paper option purchase; mark does not auto-update", "Option")
            st.success("Manual-quote simulated option purchase recorded.")
            st.rerun()

st.markdown("#### Open hypothetical options positions")
if st.session_state.options_positions:
    option_rows = []
    for sym, pos in st.session_state.options_positions.items():
        mark = float(pos.get("mark", pos["entry_premium"]))
        value = pos["contracts"] * 100 * mark
        pnl = value - pos["cost"]
        option_rows.append({
            "Contract": sym, "Type": pos["type"], "Underlying": pos["underlying"],
            "Strike": pos["strike"], "Expiry": pos["expiry"], "Contracts": pos["contracts"],
            "Entry premium": pos["entry_premium"], "Latest mark": mark,
            "Estimated value": value, "Unrealized P/L": pnl, "Quote source": pos.get("quote_source", "Unknown")
        })
    st.dataframe(pd.DataFrame(option_rows), use_container_width=True, hide_index=True)
    close_symbol = st.selectbox("Select option position to close", list(st.session_state.options_positions.keys()), key="v4_close_option")
    close_pos = st.session_state.options_positions[close_symbol]
    close_mark = float(close_pos.get("mark", close_pos["entry_premium"]))
    if st.button("Close selected option — PAPER ONLY", key="v4_close_option_button"):
        proceeds = close_pos["contracts"] * 100 * close_mark
        pnl = proceeds - close_pos["cost"]
        st.session_state.cash += proceeds
        record_trade(close_symbol, "SELL", close_pos["contracts"], close_mark * 100,
                     f"Paper close at stored mark; estimated P/L ${pnl:+.2f}", "Option")
        del st.session_state.options_positions[close_symbol]
        st.success(f"Simulated close recorded. Estimated P/L: ${pnl:+.2f}.")
        st.rerun()
    st.caption("Market-chain marks update only when a fresh chain is loaded and the held contract is present. Manual-quote marks do not auto-update. Closing uses the stored mark, not a broker fill.")
else:
    st.info("No open options positions. Load a market chain or use the manual quote fallback to create a paper position.")



# ==========================================
# VERSION 5 - AUTOMATED OPTIONS SCANNER
# ==========================================

st.header("🚀 Version 5 - Options Opportunity Scanner")

st.caption("Paper trading only. No real-money orders.")

import math

if "v5_scan_results" not in st.session_state:
    st.session_state.v5_scan_results = []

if "v5_paper_trades" not in st.session_state:
    st.session_state.v5_paper_trades = []

v5_symbols = ["AAPL", "MSFT", "NVDA", "AMD", "TSLA", "SPY", "QQQ"]

v5_symbol = st.selectbox(
    "Select underlying asset",
    v5_symbols,
    key="v5_symbol"
)

v5_price = st.number_input(
    "Current stock price ($)",
    min_value=0.01,
    value=100.00,
    step=1.00,
    key="v5_price"
)

v5_signal = st.selectbox(
    "Market direction",
    ["BULLISH", "BEARISH", "NEUTRAL"],
    key="v5_signal"
)

v5_strike = st.number_input(
    "Hypothetical strike price ($)",
    min_value=0.01,
    value=100.00,
    step=1.00,
    key="v5_strike"
)

v5_premium = st.number_input(
    "Estimated option premium per share ($)",
    min_value=0.01,
    value=2.00,
    step=0.05,
    key="v5_premium"
)

v5_expiration = st.date_input(
    "Expiration date",
    key="v5_expiration"
)

v5_contracts = st.number_input(
    "Number of contracts",
    min_value=1,
    max_value=10,
    value=1,
    step=1,
    key="v5_contracts"
)

v5_option_type = "CALL" if v5_signal == "BULLISH" else "PUT"

v5_debit = round(v5_premium * 100 * v5_contracts, 2)

v5_breakeven = (
    v5_strike + v5_premium
    if v5_option_type == "CALL"
    else v5_strike - v5_premium
)

st.subheader("Hypothetical Trade Analysis")

st.write("Underlying:", v5_symbol)
st.write("Suggested option:", v5_option_type)
st.write("Market signal:", v5_signal)
st.write("Expiration:", v5_expiration)
st.write("Strike:", f"${v5_strike:.2f}")
st.write("Estimated premium:", f"${v5_premium:.2f}")
st.write("Total debit:", f"${v5_debit:.2f}")
st.write("Breakeven:", f"${v5_breakeven:.2f}")

if st.button("SCAN OPTIONS OPPORTUNITY", key="v5_scan"):
    if v5_signal == "NEUTRAL":
        st.warning("No directional trade. Scanner recommends HOLD.")
    else:
        result = {
            "symbol": v5_symbol,
            "type": v5_option_type,
            "signal": v5_signal,
            "strike": v5_strike,
            "premium": v5_premium,
            "expiration": str(v5_expiration),
            "contracts": v5_contracts,
            "debit": v5_debit
        }

        st.session_state.v5_scan_results.append(result)

        st.success("Hypothetical opportunity generated!")

if st.session_state.v5_scan_results:
    st.subheader("Scanner Results")
    st.dataframe(st.session_state.v5_scan_results)

    st.warning(
        "These are manually entered hypothetical quotes, "
        "not live market data or verified trading signals."
    )

st.divider()

# Performance and trade journal
st.subheader("Performance & trade journal")
closed = [t for t in st.session_state.trades if t["action"] == "SELL"]
option_unrealized = sum(p["contracts"] * 100 * p.get("mark", p["entry_premium"]) - p["cost"] for p in st.session_state.options_positions.values())
stock_unrealized = unrealized
p1, p2, p3, p4 = st.columns(4)
p1.metric("Recorded sell transactions", len(closed))
p2.metric("Open options P/L", f"${option_unrealized:+.2f}")
p3.metric("Stock/crypto unrealized P/L", f"${stock_unrealized:+.2f}")
p4.metric("Total account change", f"${change_total:+.2f}")
if st.session_state.trades:
    hist = pd.DataFrame(st.session_state.trades)
    st.dataframe(hist.iloc[::-1], use_container_width=True, hide_index=True)
    st.download_button("Download trade journal CSV", hist.to_csv(index=False), "paper_trades_v4.csv", "text/csv")
else:
    st.info("No paper trades recorded yet. Your journal will appear here after simulated orders.")

st.divider()
st.caption("V4 remains a paper simulator: long-only stock/crypto positions, no margin, leverage, shorting, live execution, or broker connection. Options are modeled with estimated midpoint quotes and the standard 100-share multiplier; spreads, fees, slippage, exercise, assignment, and expiration settlement are not fully modeled. Session data may reset when the app server restarts. I'm not a financial advisor; this is not a recommendation to trade.")


# ==========================================
# VERSION 6 - PAPER TRADING ENGINE
# ==========================================

st.divider()
st.header("💹 Version 6 - Paper Trading Engine")

st.caption("Simulation only. No real-money trades.")

if "v6_balance" not in st.session_state:
    st.session_state.v6_balance = 100.00

if "v6_positions" not in st.session_state:
    st.session_state.v6_positions = []

if "v6_history" not in st.session_state:
    st.session_state.v6_history = []
v9_normalize_rows = lambda data: [] if data is None or (isinstance(data, str) and not data.strip()) else json.loads(data) if isinstance(data, str) else [json.loads(item) if isinstance(item, str) and item.strip() else item for item in data] if isinstance(data, list) else data
# VERSION 9 - LOAD SAVED PAPER TRADING DATA

if supabase is not None and not st.session_state.get("v9_loaded", False):
    try:
        account = (
            supabase.table("paper_account")
            .select("*")
            .eq("id", 1)
            .execute()
        )

        account_rows = []
        if account_rows:
            st.session_state.v6_balance = float(
                account_rows[0]["cash_balance"]
            )

        positions = (
            supabase.table("paper_positions")
            .select("*")
            .execute()
        )

        st.session_state.v6_positions = []

        position_rows = []
        for position in position_rows:
            st.session_state.v6_positions.append({
                "symbol": position["symbol"],
                "type": position["type"],
                "strike": float(position["strike"]),
                "premium": float(position["premium"]),
                "contracts": int(position["contracts"]),
                "_db_id": position["id"]
            })

        closed = (
            supabase.table("paper_trades")
            .select("*")
            .order("closed_at", desc=True)
            .execute()
        )

        closed_rows = []

        st.session_state.v7_closed_trades = [
            {
                "symbol": trade["symbol"],
                "type": trade["option_type"],
                "entry_premium": float(trade["entry_premium"]),
                "closing_premium": float(trade["closing_premium"]),
                "contracts": int(trade["contracts"]),
                "pnl": float(trade["pnl"])
            }
            for trade in closed_rows
        ]

        st.session_state.v9_loaded = True

    except Exception as e:
        st.exception(e) 

st.subheader("Paper Account")

st.metric("Available Cash", f"${st.session_state.v6_balance:.2f}")

st.metric(
    "Open Positions",
    len(st.session_state.v6_positions)
)

st.subheader("Execute Hypothetical Trade")

v6_symbol = st.selectbox(
    "Stock symbol",
    ["AAPL", "MSFT", "NVDA", "AMD", "TSLA", "SPY", "QQQ"],
    key="v6_symbol"
)

v6_type = st.selectbox(
    "Option type",
    ["CALL", "PUT"],
    key="v6_type"
)

v6_strike = st.number_input(
    "Strike price",
    min_value=0.01,
    value=100.00,
    key="v6_strike"
)

v6_premium = st.number_input(
    "Premium per share",
    min_value=0.01,
    value=2.00,
    key="v6_premium"
)

v6_contracts = st.number_input(
    "Contracts",
    min_value=1,
    max_value=10,
    value=1,
    key="v6_contracts"
)

v6_cost = round(v6_premium * 100 * v6_contracts, 2)

st.write("Total trade cost:", f"${v6_cost:.2f}")

if st.button("EXECUTE PAPER TRADE", key="v6_execute"):

    if v6_cost > st.session_state.v6_balance:
        st.error("Insufficient paper trading funds.")

    else:
        trade = {
            "symbol": v6_symbol,
            "type": v6_type,
            "strike": v6_strike,
            "premium": v6_premium,
            "contracts": v6_contracts,
            "cost": v6_cost
        }

        st.session_state.v6_balance -= v6_cost
                st.session_state.v6_balance -= v6_cost
        st.session_state.v6_positions.append(trade)

        if supabase is not None:
            supabase.table("paper_positions").insert({
                "symbol": v6_symbol,
                "type": v6_type,
                "strike": float(v6_strike),
                "premium": float(v6_premium),
                "contracts": int(v6_contracts)
            }).execute()
                if supabase is not None:
            supabase.table("paper_positions").insert({
                "symbol": v6_symbol,
                "type": v6_type,
                "strike": float(v6_strike),
                "premium": float(v6_premium),
                "contracts": int(v6_contracts)
            }).execute()

            supabase.table("paper_account").update({
                "cash_balance": float(st.session_state.v6_balance)
            }).eq("id", 1).execute()
        st.session_state.v6_history.append(trade.copy())

        st.success("Paper trade executed successfully!")

st.subheader("Open Paper Positions")

if st.session_state.v6_positions:
    st.dataframe(st.session_state.v6_positions)
else:
    st.info("No open paper positions.")

st.subheader("Paper Trade History")

if st.session_state.v6_history:
    st.dataframe(st.session_state.v6_history)
else:
    st.info("No trades recorded yet.")

if st.button("RESET PAPER ACCOUNT", key="v6_reset"):
    st.session_state.v6_balance = 100.00
    st.session_state.v6_positions = []
    st.session_state.v6_history = []
    st.success("Paper account reset.")
    st.rerun()


# ==========================================
# VERSION 7 - PERFORMANCE & RISK MANAGEMENT
# ==========================================

st.divider()
st.header("📊 Version 7 - Trading Intelligence")

st.caption("Hypothetical performance analysis. Paper trading only.")

if "v7_closed_trades" not in st.session_state:
    st.session_state.v7_closed_trades = []

if "v7_risk_percent" not in st.session_state:
    st.session_state.v7_risk_percent = 2.0

st.subheader("Risk Management")

v7_risk_percent = st.slider(
    "Maximum account risk per trade (%)",
    min_value=1.0,
    max_value=10.0,
    value=2.0,
    step=0.5,
    key="v7_risk"
)

v7_stop_percent = st.slider(
    "Stop-loss (%)",
    min_value=5,
    max_value=90,
    value=30,
    step=5,
    key="v7_stop"
)

v7_target_percent = st.slider(
    "Take-profit (%)",
    min_value=5,
    max_value=300,
    value=50,
    step=5,
    key="v7_target"
)

v7_balance = st.session_state.get("v6_balance", 100.0)

v7_max_risk = v7_balance * v7_risk_percent / 100

st.metric("Maximum planned risk", f"${v7_max_risk:.2f}")

st.subheader("Open Position Risk Analysis")

v7_positions = st.session_state.get("v6_positions", [])

if v7_positions:

    v7_analysis = []

    for trade in v7_positions:

        entry = float(trade["premium"])
        contracts = int(trade["contracts"])
        quantity = contracts * 100

        stop_price = entry * (1 - v7_stop_percent / 100)
        target_price = entry * (1 + v7_target_percent / 100)

        max_loss = round(
            (entry - stop_price) * quantity, 2
        )

        potential_profit = round(
            (target_price - entry) * quantity, 2
        )

        v7_analysis.append({
            "Symbol": trade["symbol"],
            "Option": trade["type"],
            "Entry Premium": entry,
            "Stop Premium": round(stop_price, 2),
            "Target Premium": round(target_price, 2),
            "Hypothetical Max Loss": max_loss,
            "Hypothetical Target Profit": potential_profit
        })

    st.dataframe(v7_analysis)

else:
    st.info("Execute a Version 6 paper trade to analyze positions.")

st.subheader("Performance Statistics")

v7_history = st.session_state.get("v7_closed_trades", [])

if v7_history:

    wins = sum(1 for t in v7_history if t["pnl"] > 0)
    losses = sum(1 for t in v7_history if t["pnl"] < 0)

    total = len(v7_history)
    win_rate = wins / total * 100

    total_pnl = sum(t["pnl"] for t in v7_history)

    col1, col2, col3 = st.columns(3)

    col1.metric("Closed Trades", total)
    col2.metric("Win Rate", f"{win_rate:.1f}%")
    col3.metric("Total P/L", f"${total_pnl:.2f}")

else:
    st.info("No closed trades recorded yet.")

st.subheader("Opportunity Ranking")

v7_opportunities = st.session_state.get(
    "v5_scan_results", []
)

if v7_opportunities:

    ranked = sorted(
        v7_opportunities,
        key=lambda x: x["symbol"]
    )

    st.dataframe(ranked)

else:
    st.info("Run the Version 5 scanner to populate opportunities.")

st.caption(
    "Risk estimates assume hypothetical premium changes. "
    "Actual option prices, liquidity, and execution may differ. "
    "Stop-loss and take-profit levels are analytical only; "
    "they do not automatically execute."
)


# ==========================================
# VERSION 8 - TRADE CLOSING & PROFIT/LOSS
# ==========================================

st.divider()
st.header("💰 Version 8 - Trade Closing & P/L")

st.caption("Paper trading only. Closing prices are entered manually.")

v8_positions = st.session_state.get("v6_positions", [])

if v8_positions:

    st.subheader("Close an Open Paper Position")

    v8_selected = st.selectbox(
        "Select position to close",
        options=list(range(len(v8_positions))),
        format_func=lambda i: (
            f'{v8_positions[i]["symbol"]} '
            f'{v8_positions[i]["type"]} | '
            f'Strike: ${float(v8_positions[i]["strike"]):.2f} | '
            f'Entry: ${float(v8_positions[i]["premium"]):.2f} | '
            f'Contracts: {v8_positions[i]["contracts"]}'
        ),
        key="v8_position_select"
    )

    v8_trade = v8_positions[v8_selected]

    v8_close_price = st.number_input(
        "Hypothetical closing premium per share",
        min_value=0.0,
        value=float(v8_trade["premium"]),
        step=0.05,
        format="%.2f",
        key="v8_close_price"
    )

    v8_contracts = int(v8_trade["contracts"])
    v8_entry = float(v8_trade["premium"])

    v8_closing_value = v8_close_price * 100 * v8_contracts
    v8_pnl = (
        (v8_close_price - v8_entry)
        * 100
        * v8_contracts
    )

    st.metric(
        "Hypothetical realized P/L",
        f"${v8_pnl:.2f}"
    )

    st.metric(
        "Closing proceeds",
        f"${v8_closing_value:.2f}"
    )

    if st.button("Close Paper Position", key="v8_close_button"):

        if "v7_closed_trades" not in st.session_state:
            st.session_state.v7_closed_trades = []

        st.session_state.v6_balance = (
            float(st.session_state.get("v6_balance", 0))
            + v8_closing_value
        )

        st.session_state.v7_closed_trades.append({
            "symbol": v8_trade["symbol"],
            "type": v8_trade["type"],
            "entry_premium": v8_entry,
            "closing_premium": v8_close_price,
            "contracts": v8_contracts,
            "pnl": round(v8_pnl, 2)
        })

        st.session_state.v6_positions.pop(v8_selected)

        st.success(
            f"Position closed! Realized P/L: ${v8_pnl:.2f}"
        )

        st.rerun()

else:
    st.info("No open paper positions to close.")

st.subheader("Closed Trade History")

v8_history = st.session_state.get("v7_closed_trades", [])

if v8_history:

    st.dataframe(v8_history)

    v8_total_pnl = sum(
        float(trade["pnl"]) for trade in v8_history
    )

    v8_wins = sum(
        1 for trade in v8_history if trade["pnl"] > 0
    )

    v8_losses = sum(
        1 for trade in v8_history if trade["pnl"] < 0
    )

    col1, col2, col3 = st.columns(3)

    col1.metric("Total Realized P/L", f"${v8_total_pnl:.2f}")
    col2.metric("Winning Trades", v8_wins)
    col3.metric("Losing Trades", v8_losses)

else:
    st.info("No closed trades yet.")

st.metric(
    "Paper Account Cash Balance",
    f'${float(st.session_state.get("v6_balance", 0)):.2f}'
)

st.caption(
    "Closing proceeds and P/L are hypothetical estimates. "
    "This tool does not connect to Robinhood or execute real orders."
)
