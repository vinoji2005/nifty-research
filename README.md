# NIFTY Research

**For educational purposes only.** This project is for research, backtesting, and paper trading. It does not provide investment advice or trade recommendations.

A local research and paper-trading dashboard for the 09:15–12:00 IST session.

## Install and run on macOS or Linux

Install Python 3.10+ if needed. Clone or download this repository and open Terminal in its directory.

```bash
bash run.sh
```

Open http://127.0.0.1:8811 and keep Terminal running. Stop with Ctrl+C. The first launch creates a virtual environment. The app uses the Python standard library and requires no broker account or package downloads.

## Data

- **Synthetic demo** creates 60 reproducible simulated sessions. Use it to learn the UI.
- **Historical CSV** expects candle-open timestamps with an explicit timezone, at 1- or 5-minute intervals. For example:

```csv
timestamp,open,high,low,close,volume
2025-01-06T09:15:00+05:30,23500,23512,23492,23504,0
```

  Every bar from 09:15 to noon is required for a usable session. A complete 09:15–15:30 prior session is required for the prior high/low strategy. Supply the original timestamp and OHLC values. Use zero or blank when volume is unavailable. VWAP confirmation needs genuine volume from the instrument supplied.
- **Yahoo Finance** requests recent NIFTY 50 spot candles on demand. Availability and freshness depend on the provider. The report filters out unfinished candles and skips incomplete morning sessions. Longer research windows should use CSV. Incomplete current mornings are excluded, so this is a replay and research feed.

## Strategy rules

| Strategy | Signal at candle close |
|---|---|
| ORB | Close crosses beyond the opening range |
| ORB retest | After a breakout, the level is touched and the candle closes beyond it again |
| Prior session range | Close crosses the previous complete session's high or low |
| VWAP with volume | Close crosses session VWAP and volume exceeds the preceding 20-bar average |
| MACD and RSI | MACD 12/26/9 histogram crosses zero with RSI 14 at least 55 for longs or at most 45 for shorts |
| SuperTrend | Direction flips using ATR 10 and multiplier 3 |

Indicators restart each session. MACD signals begin after 26 candles. The comparison uses the built-in parameters and the selected opening window, target, stop, and round-trip cost in index points. The default cost of 2 points is a modeling assumption. All signals begin after the opening window. Trades enter at the next available bar's open. Each strategy simulates at most one position at a time. When a stop and target both fall inside the same candle, the stop takes precedence. An opening gap through the stop fills at the opening price. Open positions exit at noon using the final morning close. Strategies are independent simulations.

Keep parameters fixed before looking at the chronological holdout. A change after reviewing it requires a fresh holdout for an independent check. The platform does not optimize parameters or estimate future accuracy. Check sample size, expectancy, average win and loss, and drawdown alongside win rate. The comparison marks zero-trade results with a blank win rate.

Spot backtests report points. The separate long-options paper journal calculates rupees from the actual contract premiums, quantity and total costs entered manually. Journal entries use browser storage and can be exported to CSV. Automated options backtests require timestamped contract-level data and execution assumptions.

## Verify

```bash
python3 -m unittest -v
```

## Market Overview

Open the Market Overview link. Research and market context use separate pages and data flows.

- **Sector strength** sorts NSE sector indices by percentage-point performance versus NIFTY 50 on the same snapshot.
- **F&O movers** shows NSE cash-market quotes for F&O-eligible stocks and ranks gains and losses from the session open.
- **Market structure** displays confirmed two-bar swing highs and lows and closes through those levels on the latest available completed 5-minute session. Click a mover to load its stock chart, or choose Show NIFTY structure.
- **Company research** shows daily close, 20- and 60-session price changes, and the 50-session moving average from Yahoo Finance, plus quarterly income, profit and EPS when NSE filings are available.

Refresh fetches a snapshot on demand. The server caches market source requests for one minute and company filings for 15 minutes. Data availability and delivery delay depend on the public providers. Panels report individual source failures and show the source timestamp where supplied.

### Research shortlist

The shortlist uses the NSE F&O-eligible cash market universe. It requires cash turnover at or above the median of stocks with usable turnover and a move of at least 0.5% in the same direction from both the session open and previous close. It ranks up to five symbols on each side by the smaller absolute move, then by turnover. These thresholds are fixed screening assumptions and have no measured predictive accuracy. Sector leaders and laggards appear as market context. Selecting a symbol opens its structure chart and company research. Verify option spreads and prices separately before recording a paper trade.

### Global context

Market Overview adds Brent and WTI futures, USD/INR and S&P 500 futures from Yahoo Finance. The provider's quote time is shown in IST. Headlines come from Google News RSS and link to the underlying coverage through the aggregator. RBI policy has a direct source link. Panels can load independently when a provider is unavailable. These inputs provide context and do not change ORB or shortlist results. A historical study of macro filters would need point-in-time quotes and headline publication timestamps.

### F&O stock research

Select an NSE stock from Market Overview and follow the stock backtest link, or type its ticker in Instrument. The backtest verifies current NSE F&O equity membership before requesting Yahoo cash-market candles. It runs three hypotheses:

| Setup | Confirmation | Stop and target |
|---|---|---|
| ORB continuation | Close outside the range, then a later candle touches the broken level and closes beyond it | Retest candle extreme, 2R target |
| Failed breakout | Close back into the opening range after a break, then retest the failed boundary and reject it | Failure/retest extreme, midpoint target |
| Trend pullback | Push outside the range, an inside candle, and a close beyond its high/low in the push direction | Inside candle extreme, 2R target |

The backtest skips entries that gap through their stop or target, enters at the next candle open, charges the configured cost in underlying points, and closes any remaining position at noon. It uses today's eligibility only to gate the selected symbol. It does not simulate historical F&O membership, derivative prices, or option-contract spreads. The shortlist highlights stocks to research; macro news, sector strength and the shortlist do not automatically change strategy rules.

## Market-hours ORB monitor

The NIFTY monitor refreshes roughly every 20 seconds while the research page is open. It displays the latest completed 5-minute candle, its age, missing candles, and the current 09:15–09:30 IST opening-range setup. The latest candle must close through a boundary to confirm a setup. A close back through that boundary invalidates the breakout premise. Missing candles block confirmation. The live monitoring window ends at 13:30 IST. Outside the research window the panel shows No trade.

First observation of each day's 09:25–09:30 IST candle is saved in a local SQLite file. Start the page before 09:30 IST, then compare first arrival and displayed range with a broker reference. First observation includes polling and network delay. A tab opened late will record a late observation. The dashboard uses Yahoo public data and market-hours timeliness requires measurement.

## Historical CE/PE replay

Attach a CSV for the selected underlying alongside historical spot candles:

```csv
timestamp,expiry,strike,side,bid,ask
2025-01-06T09:35:00+05:30,2025-01-09,23500,CE,112.5,113.5
```

Use timezone-aware, minute-aligned snapshots at potential entries and exits. The entry snapshot determines the nearest unexpired expiry and then the strike nearest the underlying entry, with lower strike winning ties. The same contract exits at the option quote timestamp corresponding to the underlying exit candle's close. Buys use ask plus slippage, sells use bid less slippage, and round-trip fees are per trade. Supply the actual quantity in units and appropriate fixed fees for the sample. This approximates fills and uses the underlying strategy to trigger exits. A missing snapshot excludes that trade and reduces coverage. Read the matched count before comparing option net P&L and underlying points. Historical option quote data is supplied by the user.
