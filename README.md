# MEXC Semi-Automatic Swing Agent — Simulation Build

## What this does
- Reads public MEXC Spot OHLCV data through CCXT.
- Scans BTC/USDT, ETH/USDT, BNB/USDT and SOL/USDT on 4-hour candles.
- Calculates EMA 20/50/200, RSI, MACD and ATR.
- Creates BUY-candidate proposals.
- Requires a human click to approve or reject each proposal.
- Approved trades are recorded in a local simulated portfolio only.
- No API keys are requested and no live orders can be placed.

## Windows setup
Open PowerShell in this folder and run:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The dashboard should open in your browser. If it does not, open the local URL printed in the terminal (usually http://localhost:8501).

## How to use
1. Click **Scan all markets**.
2. Review the indicators and any pending trade proposals.
3. Click **Approve simulated trade** or **Reject**.
4. Approved trades change only the local paper portfolio.
5. Run another scan to refresh market data.
6. Use **Close ... (simulation)** to close a paper position using the latest scanned reference price.

## Important limitations
- This is a local prototype, not a continuously running agent.
- It scans only when you click the scan button.
- It uses the latest completed 4-hour candle and public data.
- Stop-loss and take-profit are displayed as levels; this prototype does not monitor continuously or automatically trigger exits.
- It does not place real MEXC orders, and contains no private API integration.
- The RSI/EMA/MACD rules are illustrative and require robust out-of-sample testing.
- Paper fills are simplified estimates and may differ from real execution.
- Do not treat backtest or simulated results as evidence of future profitability.
