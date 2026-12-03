Market Intelligence Scanner v22

Deploy to Streamlit
1. Export existing virtual portfolios and journals before redeploying.
2. Extract this ZIP. Put every .py file and requirements.txt at the root of your GitHub repository. Include .streamlit/config.toml in its folder. Keep your real API keys in Streamlit Secrets.
3. In Streamlit Community Cloud select that repository and branch. The main file is app.py. An existing app tracking the same branch can use the updated files.
4. Existing Claude settings apply. The Kraken market pages use public market data. Set the SEC contact email in the sidebar for SEC scans.
If GitHub's upload screen hangs, check the repository in a new tab to see whether files committed. On a Chromebook, open the repository in github.dev, drag the extracted files into Explorer, open Source Control, enter an update message, then commit and push. Verify that app.py appears at the repository root.

Local startup
python -m pip install -r requirements.txt
python -m streamlit run app.py

Navigation
Today shows up to five collected developments and triggered conditions. It uses collection time since the previous visit with the same workspace code. Explore searches the loaded batch, compares assets, shows evidence and the calendar, accepts questions for Claude, and calculates the growth required by a stock valuation scenario. ARGX includes a dated worked example. Watchlist stores your rules. Paper portfolio includes the Claude desk and a separate forward-signal scorecard. All previous screens remain under More tools.

Crypto liquidity shows Kraken USD pairs, order book impact, trade samples and corresponding derivatives when available. Governance outcomes stores researcher-identified proposals, checks supplied receipts on Ethereum or Arbitrum, and optionally searches a bounded block range for the first matching transfer. Token decimals, expected recipient and governance attribution require researcher verification.

Day Trading
Select a stock or a Kraken crypto pair. The chart shows completed five-minute bars and volume-weighted average price. Record a reason, amount, stop, target and cost assumptions before queuing an independent paper setup. The simulation uses the next complete bar's open plus modeled slippage. It closes at the stop, target or session end, subject to available bars. Crypto sessions end at midnight New York time. Stocks use the NYSE session calendar. Revisit the page to settle journal entries. If a necessary bar falls outside provider history, the result can remain unscored.

Storage and coverage
Keep the private code under Save or reopen my workspace. It can reopen watch conditions, visits, governance notes and the day journal on this deployment. Anyone holding the code can access that workspace. The public signal scorecard and source feeds are shared. SQLite requires a persistent disk for long-term history. Community Cloud redeployments may reset local files. The original Claude desk is session-local. Use exports before a restart.
Scans rotate through up to 1,000 stocks and 1,000 crypto assets while the app runs. Pages report observed coverage. Delayed quotes, incomplete batches, exchange outages, rate limits or a closed session can leave gaps. Paper fills are simulations, and historical scorecards depend on what the scanner observed.
