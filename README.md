# KingSeal Crypto PaperLab 1.6.0

A lightweight Linux desktop multi-crypto EUR paper-trading lab. It uses public Kraken market data, needs no exchange account or API key, and has no real-order route. The user interface is native Tkinter with a dark, layered, glass-inspired navy/blue design. A global scroll area makes every page and the full Settings page reachable on smaller laptop screens.

## What's new in 1.6.0

- Looser, still risk-gated 1-minute entries: recent EMA cross, pullback reclaim or 5-candle breakout; three of seven confirmations are required after hard trend, volatility, volume and candle checks.
- The scanner now reports the strongest coin and the exact reason it is waiting, rather than only showing the currently selected coin.
- Candle charts use time-aware horizontal spacing, accurate low-price decimal labels, volume bars and optional entry/stop/target levels.
- Short no-trade gaps are normalized to flat zero-volume candles so indicators and charts do not jump across missing minutes.
- Market scans refresh every 30 seconds; Kraken requests remain serialized and rate-limited.
- Live paper execution and backtesting use the same updated stop/target and after-cost reward/risk model.

## What's new in 1.5.0

- Aggressive PAPER profile: 0.90% planned equity risk per trade, up to 25% position notional, 4% daily pause limit and up to 8 trade entries per day. These settings apply to virtual trading only.
- Scans active Kraken EUR markets for BTC, ETH, SOL, XRP, ADA and DOGE using a batched ticker request and sequential 1-minute OHLC requests.
- Scores every available coin setup and chooses the strongest one; only one position may be open at a time to avoid stacking correlated altcoin risk.
- Adds a clickable multi-crypto watchlist, selected-coin chart, coin-aware paper position and trade journal, and per-coin candle/cooldown tracking.
- Backtests can select the asset and use the configured paper risk limits.

## What's new in 1.4.0

- 1-minute candles are the default interval; every current BUY/WAIT/DEFENSIVE evaluation is shown in Bot Activity.
- Entries can trigger from a recent bullish EMA cross, a confirmed pullback reclaim, or a short-range breakout in an aligned uptrend.
- Seven momentum confirmations are scored; four must pass, while hard trend, volatility, volume and net reward-after-cost gates remain active.
- A paused bot no longer consumes the latest closed-candle signal; Start/Resume evaluates the current setup immediately.
- Live paper execution and chronological backtesting use matching 1-minute stop/target and cost checks.

## What's new in 1.3.0

- macOS Tahoe-inspired dark graphite interface with an in-app title strip and working window controls.
- Refined app icon, modern font selection, smoother card hierarchy and macOS-like control styling.
- Still lightweight native Tkinter for Linux Lite; no Electron, browser engine or extra Python packages.

- Scrollable workspace with mouse-wheel, touchpad, Page Up and Page Down support.
- Refreshed desktop UI: deeper navy/blue surfaces, clearer navigation, styled data tables and scrollbars, stronger visual hierarchy and a dedicated updater panel at the top of Settings.
- GitHub updater defaults to `kinseal/KingSeal-BTC-PaperLab`; the repository field is visible without scrolling through the entire Settings page. Users can save/check the source or open Releases directly.
- Linux desktop integration: application-menu entry, desktop shortcut, custom icon and `StartupWMClass` for Xfce panel grouping.
- Fixed update-check scheduling: the six-hour updater timer is no longer re-created every market refresh.
- Additional deterministic signal filters: Wilder ADX trend-strength confirmation, MACD histogram confirmation, RSI momentum slope, candle-close quality, and a maximum distance from EMA 26 to avoid chasing extended candles.
- Dashboard shows ADX and MACD histogram alongside EMA, RSI and ATR.
- Existing safety rules remain: one-shot bullish crossover, spread gate, cooldown, trade-count cap, loss-streak breaker, mark-to-market daily circuit, cost-aware sizing, fees, slippage and data validation.
- The source bundle includes an optional window icon. The release asset deliberately keeps the original v1.1.1 updater file allow-list compatible.

## Important limits

The interface is **glass-inspired**, not true OS-level acrylic blur. Tk does not expose a consistent desktop blur API across Linux window managers. The app deliberately keeps its standard-library Tkinter runtime light for older hardware.

The strategy is a transparent deterministic rule engine, **not an AI model trained on millions of articles**. More indicators and more text do not guarantee a trading edge. The entry rules balance signal frequency with trend, momentum, volatility, volume, execution-cost and position-risk checks; they do not prove profitability or eliminate losses. No strategy or software can be guaranteed error-free, profitable, or safe.

The backtest is a simplified candle-level simulation. It cannot reproduce exact intrabar price paths, order-book queue, exchange latency, market impact or every execution condition. A stop price is not a guaranteed fill price. Historical performance is not a forecast. Kraken's public OHLC endpoint returns at most 720 candles per request, so built-in tests cover limited samples rather than every BTC market regime.

## Requirements

- Linux with Python 3 and Tkinter.
- Internet access for live Kraken public market data and GitHub release checks.
- No Python package or API key required.

On Linux Lite / Ubuntu:

```bash
sudo apt install python3-tk
chmod +x run.sh install_desktop.sh release.sh sync_github.sh
./install_desktop.sh
./run.sh
```

`install_desktop.sh` installs an application-menu entry, an icon, and a desktop shortcut. To pin it to the Xfce panel, open Applications, find **KingSeal BTC PaperLab**, right-click it, and choose **Add to Panel**. Alternatively drag the app entry from the Applications Menu or Application Finder onto the panel.

## Application updater

The updater is configured by default for the public repository `kinseal/KingSeal-BTC-PaperLab`.

- Checks on startup and every six hours.
- Settings → Application Updater shows the repository input and the check/update status.
- The release must be a stable GitHub Release with the exact asset name `KingSeal_BTC_PaperLab.zip` and a valid GitHub SHA-256 digest.
- Before installation the updater checks the archive digest, expected filenames, flat paths, semantic version and app version. It backs up app files and leaves the local simulator data directory untouched.
- The app closes and restarts after the user confirms **Update now**. The paper bot is paused; it never auto-resumes after an update.

The digest checks download integrity. It is not a publisher signature. Only use a repository you control and trust.

## Publish an update to the existing GitHub repository

This version includes `.github/workflows/release.yml`, tests and `sync_github.sh`. The script copies the new sources into an existing clean local checkout, creates a version commit and annotated tag, then pushes both:

```bash
./sync_github.sh "$HOME/Downloads/KingSeal_BTC_PaperLab_v1.1.1"
```

Replace the path if your old Git folder is elsewhere. The target must have `origin` set to `https://github.com/kinseal/KingSeal-BTC-PaperLab.git`, be on `main`, and have no uncommitted changes. Pushing the tag starts GitHub Actions, which runs the tests and publishes the release asset. Monitor:

https://github.com/kinseal/KingSeal-BTC-PaperLab/actions

To build the release archive locally:

```bash
./release.sh
```

It runs compile checks and unit tests, then creates `dist/KingSeal_BTC_PaperLab.zip` and a SHA-256 file.

## Strategy outline

The bot scans active BTC, ETH, SOL, XRP, ADA and DOGE EUR spot pairs on closed one-minute candles, then ranks valid setups and opens the strongest eligible one. Triggers are a recent bullish EMA 12/26 cross, a confirmed pullback reclaim or a 5-candle breakout. Three of seven momentum confirmations are required after hard trend, volatility, volume and candle-quality checks. The scanner shows the strongest candidate and its exact wait/rejection reason. Entries are long-only; a signal is not a forecast.

Default simulation guardrails:

| Control | Default |
|---|---:|
| Planned risk per trade | 0.90% of equity |
| Position notional cap | 25% of equity |
| Daily equity-loss breaker | 4% |
| Maximum trades per day | 8 |
| Cooldown after exit | 3 closed candles |
| Loss-streak breaker | 3 consecutive losses |
| Simulated fee | 0.26% per side |
| Simulated slippage | 0.05% per side |
| Maximum spread for a new entry | 0.25% |

These are simulator parameters, not real-money allocation recommendations. Stops, slippage and daily limits cannot prevent all simulated losses.

## State and privacy

Virtual account state and update preferences are stored locally under:

```text
~/.local/share/kingseal-btc-paperlab/
```

The updater never includes or replaces this data folder. The bot always restarts paused. It pauses automatically after invalid or unavailable market data and requires manual resumption.

## Testing

```bash
python3 -m py_compile main.py updater.py
python3 -m unittest discover -s tests -v
```

## Data sources and learning references

- Kraken public Spot API: https://docs.kraken.com/api/
- Kraken public endpoints: https://support.kraken.com/articles/360000919986-public-endpoint-examples-you-can-try-them-directly-in-a-web-browser-
- Kraken API rate limits: https://support.kraken.com/articles/206548367-what-are-the-api-rate-limits-
- Kraken OHLCVT history: https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-market-data
- AFM crypto risks: https://www.afm.nl/nl-nl/consumenten/themas/crypto/risicos-van-crypto
- CFTC virtual-currency trading risks: https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/understand_risks_of_virtual_currency.html
- FINRA stop-order risks: https://www.finra.org/rules-guidance/notices/16-19
- ESMA / EU crypto-asset warning: https://www.esma.europa.eu/press-news/esma-news/eu-supervisory-authorities-warn-consumers-risks-and-limited-protection-certain
- GitHub REST API releases: https://docs.github.com/en/rest/releases/releases
