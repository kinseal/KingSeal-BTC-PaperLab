# KingSeal BTC PaperLab 1.1.1

A lightweight native Tkinter app for **BTC/EUR paper trading only**. It uses public Kraken market data, requires no exchange account or API key, and contains no authenticated exchange code or real-order route.

## What's new in 1.1.1

- One-shot EMA 12/26 bullish-crossover entries. A still-active bullish trend cannot trigger repeated entries after every exit.
- Confirmation filters: EMA 50 above/rising, RSI 50–66, ATR percentage band and minimum relative volume.
- Default planned risk capped at 0.25% equity per position and position notional capped at 15% of equity.
- Daily mark-to-market equity-loss breaker (1% default), max 3 opened trades per local day, 8 closed-candle cooldown and pause after 2 consecutive losing trades.
- Spread filter, quote/candle validation and automatic pause on feed/network/data errors. The user must manually resume after a feed problem.
- Public Kraken REST calls are serialized with a conservative 1.05-second minimum gap to respect its public market-data rate guidance.
- Simulated fees on both sides and slippage included in position sizing and trade P/L.
- Stops and targets handled conservatively. A candle touching both downside and upside levels is treated as a downside exit; a new trailing stop only becomes active on the following candle.
- Backtests use a signal on a closed candle and a fill no earlier than the next candle open, account for fees/slippage, and report a chronological 30% holdout period.
- GitHub Releases updater: checks on startup and every six hours, shows **“THIS APP IS AN OLDER VERSION · vX IS AVAILABLE”**, verifies the release asset SHA-256 digest, keeps a backup, preserves account data and restarts the app after the user chooses Update.

## Important limits

No trading strategy or software can be guaranteed error-free, profitable, or safe. This app is a transparent rule-based simulator, not a trained GPT/Claude model. It has 18 curated learning notes and source links; it does not ingest one million articles. More data does not by itself make a strategy reliable.

The backtest is a simplified candle-level simulation. It cannot reproduce the exact intrabar price path, order-book queue, exchange latency, market impact or every real execution condition. A stop price is not a guaranteed fill price. Historical performance is not a forecast. Kraken's public OHLC endpoint returns at most 720 candles per request, so the built-in backtest is useful for experimentation, not enough to validate a strategy across market regimes.

## Requirements

- Linux with Python 3 and Tkinter.
- Internet access for live Kraken public market data and release checks.
- No Python package or API key required.

On Ubuntu/Linux Lite:

```bash
sudo apt install python3-tk
chmod +x run.sh install_desktop.sh
./install_desktop.sh  # optional menu shortcut
./run.sh
```

## App updater setup (one-time)

The updater is implemented, but it needs a public GitHub repository that publishes releases. No repository is preconfigured or bundled with this build.

1. Create a public GitHub repository for this app and push the contents of this project.
2. Keep the `.github/workflows/release.yml` workflow in the repository.
3. Push a version tag matching `VERSION` and `APP_VERSION`, for example `v1.1.1`. GitHub Actions runs tests and publishes `KingSeal_BTC_PaperLab.zip` as the release asset.
4. Open **Settings → Application Updater** in the app and enter the repository as `owner/name`.
5. The app checks at startup and every six hours. When a newer release exists it shows an older-version banner. Press **Update now** to pause the paper bot, download and verify the release, back up source files, preserve your account data and restart the app.

The app only accepts a public release with the exact asset name `KingSeal_BTC_PaperLab.zip`, a valid GitHub SHA-256 digest, a matching semantic version and a flat allow-listed archive. The digest checks download integrity; it is not a publisher signature. Only use a repository you control and trust.

To build the release archive locally:

```bash
./release.sh
```

The archive is created at `dist/KingSeal_BTC_PaperLab.zip`.

## Strategy outline

The bot looks for a *fresh* EMA 12/26 bullish crossover on closed BTC/EUR candles. It also checks EMA 50 trend alignment and slope, RSI, ATR percentage and volume. A signal is not a forecast. The bot is long-only; no leverage, short selling or real orders exist.

Default simulation guardrails:

| Control | Default |
|---|---:|
| Planned risk per trade | 0.25% of equity |
| Position notional cap | 15% of equity |
| Daily equity-loss breaker | 1% |
| Maximum trades per day | 3 |
| Cooldown after exit | 8 closed candles |
| Loss-streak breaker | 2 consecutive losses |
| Simulated fee | 0.26% per side |
| Simulated slippage | 0.05% per side |
| Maximum spread for a new entry | 0.15% |

These are simulator parameters, not real-money allocation recommendations. Stops, slippage and daily limits cannot prevent all simulated losses.

## State and privacy

Virtual account state and update preferences are stored locally under:

```text
~/.local/share/kingseal-btc-paperlab/
```

The self-updater never includes or replaces this data folder. The bot always restarts paused. It will pause automatically after invalid or unavailable market data and requires manual resumption.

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
- CFTC pump-and-dump advisory: https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/beware_virtual_currency_pump_dump.html
- FINRA stop-order risks: https://www.finra.org/rules-guidance/notices/16-19
- ESMA / EU crypto-asset warning: https://www.esma.europa.eu/press-news/esma-news/eu-supervisory-authorities-warn-consumers-risks-and-limited-protection-certain
- GitHub REST API releases: https://docs.github.com/en/rest/releases/releases
