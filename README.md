# Robinhood Paper Trading Lab (free prototype)

## What this is
A paper-only Streamlit app for a $100 virtual account. It scans a small watchlist of stocks/ETFs and crypto using 5-minute Yahoo Finance bars, applies an EMA(9)/EMA(21) crossover with an RSI(14) filter, tracks simulated fractional positions, and displays an options-chain snapshot when Yahoo Finance provides it.

## Safety
- This project does **not** connect to Robinhood.
- It does **not** request your Robinhood password, API key, or secret.
- It does **not** send real orders.
- Options are displayed for research only; no options contracts are simulated or purchased.
- Free market data can be delayed, incomplete, rate-limited, or unavailable.
- The app's in-memory account resets when the app session/server restarts. Download trade history CSV before closing.

## Run locally
Python 3.10+ recommended.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Open the local URL Streamlit prints (usually http://localhost:8501).

## Free phone-friendly hosting
You can deploy the files to a private GitHub repository and use Streamlit Community Cloud if its current free-tier terms allow your app. Do not commit credentials or personal financial information. This prototype needs no secrets.

## Current strategy
- 5-minute bars.
- EMA 9 / EMA 21 bullish crossover + RSI 45–70 = BUY candidate.
- Bearish EMA cross or RSI >= 76 = SELL/exit candidate.
- Stop-loss default 2%, take-profit default 3%.
- Max position default 20% of current paper equity.
- Auto-simulation only runs after pressing Refresh / Scan.

This is a teaching prototype, not a validated profitable strategy. Backtest and paper-trade before considering any real-money use.
