import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timezone, date

st.set_page_config(page_title="Robinhood Paper Trading Lab V3", page_icon="📈", layout="wide")
DEFAULT_CASH = 100.0
STOCKS = ["SPY", "QQQ", "AAPL", "NVDA", "AMD", "TSLA"]
CRYPTOS = ["BTC-USD", "ETH-USD", "SOL-USD", "DOGE-USD"]

st.title("📈 Robinhood Paper Trading Lab — Version 3")
st.caption("Paper-only simulator • Stocks, crypto & interactive hypothetical options • No brokerage connection")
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

# Interactive options paper simulator
st.subheader("Options Paper Trading Simulator")
st.caption("Choose a CALL or PUT, load a real option-chain quote, and simulate opening or closing a position. Standard equity options are modeled as 100 shares per contract. Quotes may be delayed; this is not a broker execution.")
opt_a, opt_b, opt_c = st.columns(3)
with opt_a:
    underlying = st.selectbox("Underlying stock", STOCKS, key="v3_opt_underlying")
with opt_b:
    side = st.radio("Contract type", ["CALL", "PUT"], horizontal=True, key="v3_opt_side")
with opt_c:
    contracts_to_buy = st.number_input("Contracts", min_value=1, max_value=10, value=1, step=1, key="v3_opt_qty")

try:
    ticker = yf.Ticker(underlying)
    expiry_list = list(ticker.options)
except Exception:
    expiry_list = []

if expiry_list:
    expiry = st.selectbox("Expiration date", expiry_list, key="v3_opt_expiry")
    if st.button("Load / refresh CALL & PUT contracts"):
        try:
            chain = ticker.option_chain(expiry)
            chain_df = chain.calls.copy() if side == "CALL" else chain.puts.copy()
            chain_df["mid"] = (chain_df["bid"].fillna(0) + chain_df["ask"].fillna(0)) / 2
            chain_df = chain_df[(chain_df["bid"] > 0) & (chain_df["ask"] > 0) & (chain_df["mid"] > 0)]
            if chain_df.empty:
                st.session_state.option_contracts = []
                st.warning("No two-sided quotes were returned for this option type and expiration.")
            else:
                chain_df["spread_pct"] = (chain_df["ask"] - chain_df["bid"]) / chain_df["mid"] * 100
                chain_df = chain_df.sort_values(["spread_pct", "volume"], ascending=[True, False]).head(60)
                st.session_state.option_contracts = [{"symbol": str(r.contractSymbol), "type": side, "underlying": underlying, "expiry": expiry, "strike": float(r.strike), "bid": float(r.bid), "ask": float(r.ask), "mid": float(r.mid)} for r in chain_df.itertuples()]
                # Refresh marks for any held positions included in the returned chain.
                refreshed = {c["symbol"]: c for c in st.session_state.option_contracts}
                for key, pos in st.session_state.options_positions.items():
                    if key in refreshed:
                        pos["mark"] = refreshed[key]["mid"]
                        pos["bid"] = refreshed[key]["bid"]
                        pos["ask"] = refreshed[key]["ask"]
                st.success(f"Loaded {len(st.session_state.option_contracts)} {side} contracts. Select a strike below.")
        except Exception as exc:
            st.error(f"Could not retrieve the option chain: {exc}")
else:
    st.warning("The data provider did not return option expirations for this symbol. Try another stock later.")

contracts = st.session_state.option_contracts
if contracts:
    matching = [c for c in contracts if c["underlying"] == underlying and c["type"] == side]
    if matching:
        labels = [f"{c['type']} {c['underlying']} ${c['strike']:.2f} exp {c['expiry']} | bid ${c['bid']:.2f} / ask ${c['ask']:.2f} / mid ${c['mid']:.2f}" for c in matching]
        selected_label = st.selectbox("Choose strike / contract", labels, key="v3_opt_contract")
        chosen = matching[labels.index(selected_label)]
        est_cost = chosen["mid"] * 100 * contracts_to_buy
        st.write(f"**Estimated premium:** ${chosen['mid']:.2f} per share")
        st.write(f"**Estimated total debit:** ${est_cost:,.2f} ({contracts_to_buy} × 100 × ${chosen['mid']:.2f})")
        st.caption(f"Bid/ask spread: ${chosen['ask'] - chosen['bid']:.2f}. Midpoint is an estimate, not a guaranteed fill price.")
        if st.button("Buy selected option — PAPER ONLY", type="primary"):
            if locked:
                st.error("Daily loss guard is active; new simulated buys are paused.")
            elif est_cost > st.session_state.cash:
                st.error(f"Insufficient paper cash. This position is estimated at ${est_cost:,.2f}; available cash is ${st.session_state.cash:,.2f}. Try a lower-premium contract or reset the paper account.")
            elif chosen["symbol"] in st.session_state.options_positions:
                st.error("This exact contract is already open. Close it before opening another position in the same contract.")
            else:
                st.session_state.cash -= est_cost
                st.session_state.options_positions[chosen["symbol"]] = {**chosen, "contracts": int(contracts_to_buy), "entry_premium": chosen["mid"], "mark": chosen["mid"], "cost": est_cost, "opened_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                record_trade(chosen["symbol"], "BUY", contracts_to_buy, chosen["mid"] * 100, f"Paper {side} purchase; estimated midpoint × 100", "Option")
                st.success("Hypothetical options position opened in the paper account.")
                st.rerun()
    else:
        st.info("Press Load / refresh after changing the underlying or CALL/PUT selection.")

st.markdown("#### Open hypothetical options positions")
if st.session_state.options_positions:
    option_rows = []
    for sym, pos in st.session_state.options_positions.items():
        mark = pos.get("mark", pos["entry_premium"])
        value = pos["contracts"] * 100 * mark
        pnl = value - pos["cost"]
        option_rows.append({"Contract": sym, "Type": pos["type"], "Underlying": pos["underlying"], "Strike": pos["strike"], "Expiry": pos["expiry"], "Contracts": pos["contracts"], "Entry premium": pos["entry_premium"], "Latest mark": mark, "Estimated value": value, "Unrealized P/L": pnl})
    st.dataframe(pd.DataFrame(option_rows), use_container_width=True, hide_index=True)
    close_symbol = st.selectbox("Select option position to close", list(st.session_state.options_positions.keys()), key="v3_close_option")
    close_pos = st.session_state.options_positions[close_symbol]
    close_mark = close_pos.get("mark", close_pos["entry_premium"])
    if st.button("Close selected option — PAPER ONLY"):
        proceeds = close_pos["contracts"] * 100 * close_mark
        pnl = proceeds - close_pos["cost"]
        st.session_state.cash += proceeds
        record_trade(close_symbol, "SELL", close_pos["contracts"], close_mark * 100, f"Paper close at latest stored midpoint; estimated P/L ${pnl:+.2f}", "Option")
        del st.session_state.options_positions[close_symbol]
        st.success(f"Simulated close recorded. Estimated trade P/L: ${pnl:+.2f}. Refresh the option chain before closing for a newer available quote.")
        st.rerun()
    st.caption("Option marks update when you load/refresh the matching underlying, CALL/PUT side, and expiration chain. If no fresh quote is available, the last stored mark is retained.")
else:
    st.info("No open options positions. Load a CALL or PUT chain, select a contract, and buy it with paper cash to begin.")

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
    st.download_button("Download trade journal CSV", hist.to_csv(index=False), "paper_trades_v3.csv", "text/csv")
else:
    st.info("No paper trades recorded yet. Your journal will appear here after simulated orders.")

st.divider()
st.caption("V3 remains a paper simulator: long-only stock/crypto positions, no margin, leverage, shorting, live execution, or broker connection. Options are modeled with estimated midpoint quotes and the standard 100-share multiplier; spreads, fees, slippage, exercise, assignment, and expiration settlement are not fully modeled. Session data may reset when the app server restarts. I'm not a financial advisor; this is not a recommendation to trade.")
