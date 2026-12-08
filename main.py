#!/usr/bin/env python3
"""KingSeal Crypto PaperLab — lightweight, API-key-free EUR crypto paper trading lab.

Uses public Kraken market data only. It cannot place real orders.
Standard library only (Tkinter required for the GUI).
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import tkinter as tk
from tkinter import ttk, messagebox

APP_NAME = "KingSeal Crypto PaperLab"
APP_VERSION = "1.6.0"
STATE_SCHEMA_VERSION = 3
UPDATE_ASSET_NAME = "KingSeal_BTC_PaperLab.zip"
DEFAULT_UPDATE_REPO = "kinseal/KingSeal-BTC-PaperLab"
API_BASE = "https://api.kraken.com/0/public"
PAIR = "XBTEUR"
POLL_SECONDS = 30
DEFAULT_INTERVAL = 1
STARTING_BALANCE = 1000.0
# Kraken asks public REST market-data clients to stay at or below one request/second.
_KRAKEN_REQUEST_LOCK = threading.Lock()
_KRAKEN_LAST_REQUEST_AT = 0.0
_KRAKEN_MIN_REQUEST_GAP_SECONDS = 1.05

# macOS Tahoe-inspired graphite + ice-blue palette.
# Tk stays lightweight; this is a native Linux desktop UI, not a macOS binary.
BG = "#0b0c10"
PANEL = "#191b22"
PANEL2 = "#12141a"
BORDER = "#30343e"
TEXT = "#f5f5f7"
MUTED = "#a0a4af"
BLUE = "#84b8ff"
CYAN = "#b5d3ff"
GREEN = "#30d158"
RED = "#ff453a"
AMBER = "#ff9f0a"
GLASS_HIGHLIGHT = "#46505f"

DATA_DIR = Path.home() / ".local" / "share" / "kingseal-btc-paperlab"
STATE_FILE = DATA_DIR / "state.json"
APP_CONFIG_FILE = DATA_DIR / "config.json"

INTERVALS = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
# The scanner only trades these EUR spot markets. AssetPairs is checked at runtime,
# so pairs that are not currently online are skipped rather than guessed.
CRYPTO_ASSETS = {
    "BTC": {"name": "Bitcoin", "bases": {"XBT", "BTC"}, "fallback_pair": "XBTEUR"},
    "ETH": {"name": "Ethereum", "bases": {"ETH"}, "fallback_pair": "ETHEUR"},
    "SOL": {"name": "Solana", "bases": {"SOL"}, "fallback_pair": "SOLEUR"},
    "XRP": {"name": "XRP", "bases": {"XRP"}, "fallback_pair": "XRPEUR"},
    "ADA": {"name": "Cardano", "bases": {"ADA"}, "fallback_pair": "ADAEUR"},
    "DOGE": {"name": "Dogecoin", "bases": {"XDG", "DOGE"}, "fallback_pair": "XDGEUR"},
}
_KRAKEN_EUR_PAIR_CACHE: dict[str, dict[str, str]] | None = None

KNOWLEDGE = [
    {
        "category": "Market foundations", "title": "1. What the BTC/EUR market price means",
        "body": "BTC/EUR is the price at which Bitcoin is currently traded against the euro on a particular venue. The displayed last-trade price is not a guaranteed price for your next order. The bid is what buyers currently offer; the ask is what sellers currently request. Their difference is the spread. Prices can differ slightly between exchanges because each venue has its own order book.",
        "risk": "A chart price is an observation, not a promise that an order could have filled at exactly that price.",
        "source": "Kraken public market-data examples", "url": "https://support.kraken.com/articles/360000919986-public-endpoint-examples-you-can-try-them-directly-in-a-web-browser-"
    },
    {
        "category": "Market foundations", "title": "2. OHLCV candles: read the whole bar",
        "body": "Each candle contains Open, High, Low and Close (OHLC). Volume records how much traded during the interval. A green/up candle closes above its open; a red/down candle closes below. A candle's wick shows prices reached but not maintained by the close. This app plots real Kraken OHLC candles and volume, not generated chart data.",
        "risk": "The newest candle may still be forming. This app excludes the last possibly incomplete Kraken candle from its closed-candle signal calculations.",
        "source": "Kraken historical OHLCVT data guide", "url": "https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-market-data"
    },
    {
        "category": "Trend tools", "title": "3. Exponential moving averages (EMA)",
        "body": "An EMA smooths prices while giving more weight to recent observations. A fast EMA reacts sooner than a slow EMA. A fast EMA above a slow EMA can describe an upward trend; the reverse can describe a downward trend. This app observes EMA 12, EMA 26 and EMA 50 as context, not as a guaranteed prediction.",
        "risk": "Moving averages lag. In sideways markets they can repeatedly switch direction and create losing trades after fees.",
        "source": "Fidelity — Exponential Moving Average (EMA)", "url": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/ema"
    },
    {
        "category": "Momentum tools", "title": "4. Relative Strength Index (RSI)",
        "body": "RSI compares average recent upward and downward price changes on a 0–100 scale. Traders often watch levels such as 30 and 70, but those are not automatic buy/sell instructions. In a strong trend RSI can remain high or low for a long time. PaperLab uses RSI as a filter alongside trend, never as a standalone signal.",
        "risk": "An RSI reading can stay overbought while price keeps rising, or oversold while price keeps falling.",
        "source": "Fidelity — Relative Strength Index (RSI)", "url": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI"
    },
    {
        "category": "Volatility", "title": "5. Average True Range (ATR)",
        "body": "ATR estimates recent price movement, including gaps between candles. It measures volatility, not direction. A larger ATR means price has recently moved more per candle. PaperLab uses ATR to scale a simulated protective stop and position size, so risk is not based on a fixed euro distance in every market regime.",
        "risk": "A stop based on ATR can still be passed during a fast move. In real markets the fill can be worse than the stop level.",
        "source": "Fidelity — Average True Range (ATR)", "url": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr"
    },
    {
        "category": "Risk management", "title": "6. Position sizing: decide the loss before the trade",
        "body": "Position sizing starts with a maximum planned loss, then relates that amount to the distance between entry and stop. PaperLab's aggressive default PAPER profile plans 0.90% equity risk per position and caps notional value at 25% of equity. These are simulator settings only, not a recommended real-money allocation; planned risk is not a guaranteed maximum loss.",
        "risk": "The planned risk is not a guaranteed maximum loss. Gaps, slippage, data outages and software faults can make actual execution worse.",
        "source": "KingSeal BTC PaperLab risk model", "url": "https://www.afm.nl/nl-nl/consumenten/themas/crypto/risicos-van-crypto"
    },
    {
        "category": "Risk management", "title": "7. Stop-loss orders are not magic protection",
        "body": "A stop is a rule to exit when price reaches a threshold. A stop-market order generally prioritizes execution after triggering, not the exact stop price. In volatile conditions the fill may be materially different. PaperLab models stop exits on historical candle data and deliberately treats ambiguous bars conservatively.",
        "risk": "A stop can trigger on a short-lived spike, and the next available price can be far from the stop.",
        "source": "FINRA Regulatory Notice 16-19", "url": "https://www.finra.org/rules-guidance/notices/16-19"
    },
    {
        "category": "Trading costs", "title": "8. Fees, spread and slippage",
        "body": "A strategy must overcome trading costs before it has a net profit. Fees apply to buys and sells; spread is the gap between bid and ask; slippage is the difference between the assumed price and the actual fill. PaperLab subtracts a configurable simulated fee and slippage on both sides of each trade. The defaults are estimates, not a quote from an exchange account.",
        "risk": "A strategy that looks profitable before costs may lose after fees and slippage, especially when it trades frequently.",
        "source": "Kraken API / market data documentation", "url": "https://docs.kraken.com/api/"
    },
    {
        "category": "Testing", "title": "9. Backtesting without fooling yourself",
        "body": "A backtest applies a defined rule set to historical candles. It can reveal how that rule behaved on the selected sample, but it does not predict future results. Use chronological data, include costs, avoid using future information, and test multiple market regimes. PaperLab's backtest is a simplified candle-level simulation; it is not an exchange execution simulator.",
        "risk": "Historical performance can be unrepresentative. Candle-only data cannot reconstruct queue position, exact intrabar order or all market impact.",
        "source": "SBAI — Framework to assess backtesting results", "url": "https://www.sbai.org/static/a7fc0b57-9c84-4b72-adae25e4bfae1be2/ARP-Backtesting.pdf"
    },
    {
        "category": "Testing", "title": "10. Overfitting and curve fitting",
        "body": "Overfitting happens when parameters are tuned to fit past data so closely that the strategy fails on new data. Testing many indicators and thresholds until one looks excellent creates false confidence. Keep the strategy simple, record every change, and evaluate it on later data that was not used to design it.",
        "risk": "A very impressive historical result may be a symptom of overfitting rather than a durable edge.",
        "source": "PaperLab educational note on overfitting", "url": "https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/overview"
    },
    {
        "category": "Market risks", "title": "11. Bitcoin volatility and drawdowns",
        "body": "Bitcoin prices can move sharply in either direction. A drawdown is the decline from an equity peak to a later trough. A strategy may have many small wins and still suffer a large drawdown. PaperLab tracks equity and peak-to-trough drawdown to make this visible.",
        "risk": "EU and Dutch regulators warn that crypto-assets can be highly volatile and consumers can lose some or all of the money invested.",
        "source": "AFM — Risico's van crypto", "url": "https://www.afm.nl/nl-nl/consumenten/themas/crypto/risicos-van-crypto"
    },
    {
        "category": "Market risks", "title": "12. Liquidity and execution risk",
        "body": "Liquidity describes how much can be traded without moving the price too much. A liquid market can still become disorderly during sudden events. A last-traded price does not show the full order book or guarantee that a large order could be filled there. PaperLab uses public ticker and candle information and does not model full order-book depth.",
        "risk": "The simulator can be more optimistic than a real order during fast markets or thin liquidity.",
        "source": "CFTC — Understand the Risks of Virtual Currency Trading", "url": "https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/understand_risks_of_virtual_currency.html"
    },
    {
        "category": "Market risks", "title": "13. News, rumours and manipulation",
        "body": "Social posts, rumours and influencer promotions can be incomplete or misleading. A price spike is not proof of reliable information. This version of PaperLab intentionally does not scrape social media or treat headlines as trading signals; it only analyzes exchange market data and its built-in educational sources.",
        "risk": "Do not buy because of a sudden online tip or a promise of guaranteed returns. Pump-and-dump schemes can leave late buyers with losses.",
        "source": "CFTC — Beware Virtual Currency Pump-and-Dump Schemes", "url": "https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/beware_virtual_currency_pump_dump.html"
    },
    {
        "category": "Bot operations", "title": "14. Data outages and stale prices",
        "body": "An automated system depends on timely and correct data. API downtime, network loss, rate limits, malformed responses or a frozen interface can invalidate a signal. PaperLab labels the feed status and timestamp, retains previous data only as a display fallback, and blocks new simulated orders when data is stale.",
        "risk": "A stale display must never be treated as a current market price. Public endpoints also have rate limits.",
        "source": "Kraken API rate limits", "url": "https://support.kraken.com/articles/206548367-what-are-the-api-rate-limits-"
    },
    {
        "category": "Bot operations", "title": "15. API keys and account security",
        "body": "Public market data does not require an exchange API key. Account balances and order placement are private operations and require authentication. This app deliberately implements no authenticated endpoints and has no code path for placing real orders. Never paste exchange secrets into an unknown program.",
        "risk": "A leaked trading key can expose account functions. This app does not need or request keys, passwords or seed phrases.",
        "source": "Kraken public endpoint examples", "url": "https://support.kraken.com/articles/360000919986-public-endpoint-examples-you-can-try-them-directly-in-a-web-browser-"
    },
    {
        "category": "Trading psychology", "title": "16. FOMO, revenge trading and discipline",
        "body": "FOMO is fear of missing out and can lead to chasing a move after much of it has already happened. Revenge trading means increasing risk to recover a loss. A rules-based system should wait for predefined conditions and record every decision. PaperLab logs why it entered, exited or skipped a trade.",
        "risk": "Automation can repeat a bad rule faster; it does not remove emotional or design mistakes from the person who configured it.",
        "source": "AFM — Crypto risks", "url": "https://www.afm.nl/nl-nl/consumenten/themas/crypto"
    },
    {
        "category": "Limitations", "title": "17. What this bot can and cannot know",
        "body": "This application is a transparent rule-based trading simulator, not a trained large language model. It has no hidden knowledge of future prices, private order flow, breaking news or exchange account state. Its built-in library is a curated set of learning notes and regulator/exchange references, not one million articles. It uses indicators calculated from real one-minute EUR spot candles for BTC, ETH, SOL, XRP, ADA and DOGE when those Kraken markets are online.",
        "risk": "Signals are hypotheses, not financial advice or promises. A strategy may stop working as market conditions change.",
        "source": "AFM and ESMA crypto-asset warnings", "url": "https://www.esma.europa.eu/press-news/esma-news/eu-supervisory-authorities-warn-consumers-risks-and-limited-protection-certain"
    },
    {
        "category": "Risk management", "title": "18. Daily loss limits and emergency stops",
        "body": "PaperLab measures daily equity loss using realized and unrealized P/L. At the 4% default threshold it pauses new entries and attempts to close an open virtual position on the next valid quote. The daily circuit is not a guaranteed maximum-loss boundary.",
        "risk": "A daily limit is a guardrail, not a guarantee that losses cannot exceed the limit.",
        "source": "KingSeal BTC PaperLab risk model", "url": "https://www.afm.nl/nl-nl/consumenten/themas/crypto/risicos-van-crypto"
    },
]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def fmt_eur(value: float) -> str:
    return f"€{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_pct(value: float) -> str:
    return f"{value:+.2f}%"


def load_app_config() -> dict[str, Any]:
    try:
        data = json.loads(APP_CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def save_app_config(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = APP_CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(APP_CONFIG_FILE)


def finite_positive(value: Any) -> bool:
    try:
        return math.isfinite(float(value)) and float(value) > 0
    except (TypeError, ValueError):
        return False


def request_json(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    query = urllib.parse.urlencode(params or {})
    url = f"{API_BASE}/{path}" + (f"?{query}" if query else "")
    req = urllib.request.Request(url, headers={"User-Agent": f"KingSeal-BTC-PaperLab/{APP_VERSION}"})
    global _KRAKEN_LAST_REQUEST_AT
    # Serialize every public REST request (ticker, OHLC and backtest) and leave
    # a conservative gap so rapid UI actions cannot accidentally flood Kraken.
    with _KRAKEN_REQUEST_LOCK:
        now = time.monotonic()
        wait = _KRAKEN_MIN_REQUEST_GAP_SECONDS - (now - _KRAKEN_LAST_REQUEST_AT)
        if wait > 0:
            time.sleep(wait)
        with urllib.request.urlopen(req, timeout=12) as response:
            raw = response.read()
        _KRAKEN_LAST_REQUEST_AT = time.monotonic()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("Kraken returned malformed JSON.")
    if data.get("error"):
        errors = data["error"] if isinstance(data["error"], list) else [str(data["error"])]
        raise RuntimeError("Kraken: " + "; ".join(map(str, errors)))
    result = data.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Kraken response has no valid result object.")
    return result


def format_market_price(value: float) -> str:
    """Format coin prices without hiding small EUR prices behind 2-decimal rounding."""
    magnitude = abs(float(value))
    if magnitude >= 1000:
        decimals = 2
    elif magnitude >= 10:
        decimals = 3
    elif magnitude >= 1:
        decimals = 4
    elif magnitude >= 0.01:
        decimals = 5
    else:
        decimals = 7
    return f"{value:,.{decimals}f}"


def normalize_candle_gaps(candles: list[dict[str, float]], interval_seconds: int = 60,
                          max_gap_candles: int = 5) -> list[dict[str, float]]:
    """Insert flat, zero-volume candles for short no-trade gaps; preserve large gaps."""
    if not candles:
        return []
    interval_seconds = max(1, int(interval_seconds))
    output: list[dict[str, float]] = [dict(candles[0])]
    for candle in candles[1:]:
        previous = output[-1]
        delta = float(candle["time"]) - float(previous["time"])
        missing = int(round(delta / interval_seconds)) - 1 if delta > interval_seconds * 1.5 else 0
        if 0 < missing <= max_gap_candles and abs(delta - (missing + 1) * interval_seconds) <= interval_seconds * 0.2:
            close = float(previous["close"])
            for step in range(1, missing + 1):
                output.append({
                    "time": float(previous["time"] + interval_seconds * step),
                    "open": close, "high": close, "low": close, "close": close, "volume": 0.0,
                })
        output.append(dict(candle))
    return output[-720:]


def fetch_market(interval: int, pair: str = PAIR) -> tuple[dict[str, Any], list[dict[str, float]]]:
    ticker_result = request_json("Ticker", {"pair": pair})
    if not ticker_result:
        raise RuntimeError("Kraken returned no BTC/EUR ticker.")
    ticker = next(iter(ticker_result.values()))
    if not isinstance(ticker, dict):
        raise RuntimeError("Kraken returned a malformed BTC/EUR ticker.")
    for field in ("c", "b", "a"):
        values = ticker.get(field)
        if not isinstance(values, (list, tuple)) or not values or not finite_positive(values[0]):
            raise RuntimeError(f"Kraken ticker field {field!r} is missing or invalid.")
    last, bid, ask = (float(ticker[k][0]) for k in ("c", "b", "a"))
    if bid > ask or ask < last * 0.5 or bid > last * 1.5:
        raise RuntimeError("Kraken returned an inconsistent BTC/EUR quote.")

    ohlc_result = request_json("OHLC", {"pair": pair, "interval": interval})
    keys = [k for k in ohlc_result if k != "last"]
    if not keys:
        raise RuntimeError("Kraken returned no OHLC series for BTC/EUR.")
    raw = ohlc_result[keys[0]]
    if not isinstance(raw, list) or len(raw) < 2:
        raise RuntimeError("Kraken returned an incomplete OHLC series.")
    candles: list[dict[str, float]] = []
    # Kraken's final OHLC row is the currently-forming candle; do not use it for closed-bar signals.
    for row in raw[:-1]:
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            raise RuntimeError("Kraken returned a malformed OHLC candle.")
        candle = {
            "time": float(row[0]), "open": float(row[1]), "high": float(row[2]),
            "low": float(row[3]), "close": float(row[4]), "volume": float(row[6])
        }
        values = list(candle.values())
        if not all(math.isfinite(x) for x in values):
            raise RuntimeError("Kraken returned a non-finite OHLC value.")
        if min(candle["open"], candle["high"], candle["low"], candle["close"]) <= 0 or candle["volume"] < 0:
            raise RuntimeError("Kraken returned an impossible OHLCV value.")
        if candle["high"] < max(candle["open"], candle["close"], candle["low"]) or candle["low"] > min(candle["open"], candle["close"], candle["high"]):
            raise RuntimeError("Kraken returned inconsistent candle high/low values.")
        if candles and candle["time"] <= candles[-1]["time"]:
            raise RuntimeError("Kraken OHLC timestamps are not strictly increasing.")
        candles.append(candle)
    candles = normalize_candle_gaps(candles, interval * 60)
    if len(candles) < 101:
        raise RuntimeError(f"Not enough closed candles returned ({len(candles)}); at least 101 are required.")
    return ticker, candles


def resolve_eur_crypto_pairs(catalog: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Resolve the allow-listed assets to Kraken's currently online EUR pair IDs."""
    resolved: dict[str, dict[str, str]] = {}
    for internal_key, raw in catalog.items():
        if not isinstance(raw, dict):
            continue
        status = str(raw.get("status", "online")).lower()
        if status not in {"online", "post_only"}:
            continue
        wsname = str(raw.get("wsname", "")).upper()
        altname = str(raw.get("altname", internal_key)).upper().replace("/", "")
        if wsname and "/" in wsname:
            base, quote = wsname.split("/", 1)
            if quote != "EUR":
                continue
        else:
            if not altname.endswith("EUR"):
                continue
            base = altname[:-3]
        for symbol, spec in CRYPTO_ASSETS.items():
            if base in spec["bases"]:
                resolved[symbol] = {"key": str(internal_key), "pair": altname}
                break
    return resolved


def fetch_multi_market(interval: int = 1) -> dict[str, dict[str, Any]]:
    """Fetch one batched ticker plus one OHLC request per active EUR coin.

    This is deliberately sequential and rate-limited by request_json. On the
    user's low-power laptop it scans a small allow-list rather than all markets.
    """
    global _KRAKEN_EUR_PAIR_CACHE
    if _KRAKEN_EUR_PAIR_CACHE is None:
        catalog = request_json("AssetPairs")
        _KRAKEN_EUR_PAIR_CACHE = resolve_eur_crypto_pairs(catalog)
    pair_map = _KRAKEN_EUR_PAIR_CACHE
    if not pair_map:
        raise RuntimeError("Kraken returned no supported online EUR crypto pairs.")

    requested = {k: v for k, v in pair_map.items() if k in CRYPTO_ASSETS}
    tickers = request_json("Ticker", {"pair": ",".join(v["pair"] for v in requested.values())})
    markets: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for symbol, meta in requested.items():
        # Kraken usually returns the internal AssetPairs key; fall back to the
        # public altname for response variants that use that key instead.
        ticker = tickers.get(meta["key"]) or tickers.get(meta["pair"])
        if not isinstance(ticker, dict):
            errors.append(f"{symbol}: ticker unavailable")
            continue
        try:
            for field in ("c", "b", "a"):
                values = ticker.get(field)
                if not isinstance(values, (list, tuple)) or not values or not finite_positive(values[0]):
                    raise RuntimeError(f"invalid ticker field {field}")
            last, bid, ask = (float(ticker[k][0]) for k in ("c", "b", "a"))
            if bid > ask or ask < last * 0.5 or bid > last * 1.5:
                raise RuntimeError("inconsistent bid/ask quote")
            ohlc_result = request_json("OHLC", {"pair": meta["pair"], "interval": interval})
            keys = [k for k in ohlc_result if k != "last"]
            if not keys:
                raise RuntimeError("no OHLC series")
            raw = ohlc_result[keys[0]]
            if not isinstance(raw, list) or len(raw) < 102:
                raise RuntimeError("fewer than 101 closed candles returned")
            candles: list[dict[str, float]] = []
            for row in raw[:-1]:
                if not isinstance(row, (list, tuple)) or len(row) < 7:
                    raise RuntimeError("malformed OHLC row")
                candle = {
                    "time": float(row[0]), "open": float(row[1]), "high": float(row[2]),
                    "low": float(row[3]), "close": float(row[4]), "volume": float(row[6]),
                }
                if not all(math.isfinite(x) for x in candle.values()):
                    raise RuntimeError("non-finite OHLC value")
                if min(candle["open"], candle["high"], candle["low"], candle["close"]) <= 0 or candle["volume"] < 0:
                    raise RuntimeError("impossible OHLCV value")
                if candle["high"] < max(candle["open"], candle["close"], candle["low"]) or candle["low"] > min(candle["open"], candle["close"], candle["high"]):
                    raise RuntimeError("inconsistent candle high/low")
                if candles and candle["time"] <= candles[-1]["time"]:
                    raise RuntimeError("non-increasing candle timestamps")
                candles.append(candle)
            markets[symbol] = {
                "ticker": ticker, "candles": normalize_candle_gaps(candles, interval * 60), "pair": meta["pair"],
                "name": CRYPTO_ASSETS[symbol]["name"],
            }
        except Exception as exc:
            errors.append(f"{symbol}: {exc}")
    if not markets:
        detail = "; ".join(errors[:4])
        raise RuntimeError("No crypto markets could be loaded. " + detail)
    return markets


def ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def rsi(values: list[float], period: int = 14) -> list[float]:
    if not values:
        return []
    out = [50.0] * len(values)
    if len(values) <= period:
        return out
    gains, losses = [], []
    for i in range(1, len(values)):
        change = values[i] - values[i - 1]
        gains.append(max(change, 0.0)); losses.append(max(-change, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    out[period] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    for i in range(period + 1, len(values)):
        gain = gains[i - 1]; loss = losses[i - 1]
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    return out


def atr(candles: list[dict[str, float]], period: int = 14) -> list[float]:
    if not candles:
        return []
    tr = [candles[0]["high"] - candles[0]["low"]]
    for i in range(1, len(candles)):
        c, p = candles[i], candles[i - 1]["close"]
        tr.append(max(c["high"] - c["low"], abs(c["high"] - p), abs(c["low"] - p)))
    out = [tr[0]] * len(tr)
    if len(tr) > period:
        out[period - 1] = sum(tr[:period]) / period
        for i in range(period, len(tr)):
            out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    return out


def adx(candles: list[dict[str, float]], period: int = 14) -> list[float]:
    """Wilder ADX. Values before the warm-up window are zero, never guessed."""
    n = len(candles)
    out = [0.0] * n
    if n < period * 2 + 1:
        return out
    tr = [0.0] * n
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    for i in range(1, n):
        up = candles[i]["high"] - candles[i - 1]["high"]
        down = candles[i - 1]["low"] - candles[i]["low"]
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
        previous_close = candles[i - 1]["close"]
        tr[i] = max(candles[i]["high"] - candles[i]["low"],
                    abs(candles[i]["high"] - previous_close),
                    abs(candles[i]["low"] - previous_close))

    smooth_tr = sum(tr[1:period + 1])
    smooth_plus = sum(plus_dm[1:period + 1])
    smooth_minus = sum(minus_dm[1:period + 1])
    dx = [0.0] * n
    for i in range(period, n):
        if i > period:
            smooth_tr = smooth_tr - smooth_tr / period + tr[i]
            smooth_plus = smooth_plus - smooth_plus / period + plus_dm[i]
            smooth_minus = smooth_minus - smooth_minus / period + minus_dm[i]
        if smooth_tr > 0:
            plus_di = 100.0 * smooth_plus / smooth_tr
            minus_di = 100.0 * smooth_minus / smooth_tr
            denominator = plus_di + minus_di
            dx[i] = 100.0 * abs(plus_di - minus_di) / denominator if denominator > 0 else 0.0

    first_adx_index = period * 2 - 1
    initial_dx = dx[period:first_adx_index + 1]
    if len(initial_dx) != period:
        return out
    out[first_adx_index] = sum(initial_dx) / period
    for i in range(first_adx_index + 1, n):
        out[i] = (out[i - 1] * (period - 1) + dx[i]) / period
    return out


def calculate_indicators(candles: list[dict[str, float]]) -> dict[str, list[float]]:
    closes = [c["close"] for c in candles]
    fast = ema(closes, 12)
    slow = ema(closes, 26)
    macd_line = [a - b for a, b in zip(fast, slow)]
    macd_signal = ema(macd_line, 9)
    macd_hist = [a - b for a, b in zip(macd_line, macd_signal)]
    return {"ema12": fast, "ema26": slow, "ema50": ema(closes, 50),
            "rsi14": rsi(closes, 14), "atr14": atr(candles, 14),
            "adx14": adx(candles, 14), "macd_hist": macd_hist}


def entry_setup_at(candles: list[dict[str, float]], ind: dict[str, list[float]], i: int) -> tuple[bool, str]:
    """Find actionable 1-minute long setups without requiring a perfect indicator stack.

    Triggers are a recent EMA cross, a pullback reclaim, or a confirmed short-range
    breakout. Hard safety/quality gates remain; the score is a confirmation aid,
    not a probability or a prediction.
    """
    if i < 100:
        return False, "Waiting for 100 closed candles to warm up trend indicators."
    required = ("ema12", "ema26", "ema50", "rsi14", "atr14", "adx14", "macd_hist")
    if any(key not in ind or len(ind[key]) <= i for key in required):
        return False, "Indicator data is incomplete; new entries are blocked."

    candle = candles[i]
    previous = candles[i - 1]
    fast, slow, trend = ind["ema12"][i], ind["ema26"][i], ind["ema50"][i]
    prev_fast = ind["ema12"][i - 1]
    price = float(candle["close"])
    rsi_value = float(ind["rsi14"][i])
    atr_value = float(ind["atr14"][i])
    adx_value = float(ind["adx14"][i])
    macd_now, macd_prev = float(ind["macd_hist"][i]), float(ind["macd_hist"][i - 1])
    if not finite_positive(price) or not finite_positive(atr_value):
        return False, "Price or ATR is invalid; entry blocked."

    atr_pct = atr_value / price * 100.0
    ema50_rising = trend >= ind["ema50"][max(0, i - 5)] * 0.999
    volume_window = [float(c["volume"]) for c in candles[max(0, i - 20):i]]
    avg_volume = sum(volume_window) / len(volume_window) if volume_window else 0.0
    volume_floor_ok = avg_volume <= 0 or candle["volume"] >= avg_volume * 0.10
    candle_range = max(float(candle["high"]) - float(candle["low"]), 1e-12)
    close_location = (price - float(candle["low"])) / candle_range
    bullish_close = price >= float(candle["open"]) * 0.998 and close_location >= 0.32
    extension_atr = (price - slow) / atr_value

    cross_start = max(1, i - 7)
    recent_cross = any(
        ind["ema12"][j - 1] <= ind["ema26"][j - 1]
        and ind["ema12"][j] > ind["ema26"][j]
        for j in range(cross_start, i + 1)
    )
    pullback_reclaim = (
        fast >= slow * 0.995 and price > fast * 0.998 and bullish_close
        and (previous["close"] <= prev_fast * 1.0001
             or candle["low"] <= fast - 0.20 * atr_value)
    )
    prior_highs = [float(c["high"]) for c in candles[max(0, i - 5):i]]
    breakout = bool(prior_highs) and price > max(prior_highs) * 1.00005 and close_location >= 0.42
    trigger = recent_cross or pullback_reclaim or breakout

    # MACD is allowed to be slightly below zero during a turn, but it must not
    # be deteriorating sharply. RSI/ADX contribute to the score, not a hard wall.
    macd_ok = macd_now >= macd_prev - atr_value * 0.025 or macd_now > 0.0
    score_checks = [
        ema50_rising,
        40.0 <= rsi_value <= 74.0,
        adx_value >= 12.0,
        macd_now > 0.0,
        avg_volume <= 0 or candle["volume"] >= avg_volume * 0.60,
        close_location >= 0.58,
        extension_atr <= 1.80,
    ]
    score = sum(1 for passed in score_checks if passed)
    minimum_score = 3

    filters = [
        (trigger, "No recent bullish cross, EMA pullback reclaim or 5-candle breakout."),
        (price >= trend * 0.995 and fast >= slow * 0.995,
         "Price and short EMAs are not aligned with the medium-term trend."),
        (32.0 <= rsi_value <= 84.0, f"RSI {rsi_value:.1f} is outside the 32–84 momentum band."),
        (macd_ok, "MACD momentum is falling too quickly."),
        (0.008 <= atr_pct <= 2.00,
         f"One-minute volatility is outside 0.008–2.00% (ATR {atr_pct:.3f}%)."),
        (extension_atr <= 3.50, "Price is too far above EMA 26; the bot will not chase."),
        (bullish_close, "Latest closed candle has no bullish close confirmation."),
        (volume_floor_ok, "Volume is extremely weak versus its recent average."),
        (score >= minimum_score,
         f"Only {score}/7 momentum confirmations passed; at least {minimum_score}/7 are required."),
    ]
    failed = [reason for ok, reason in filters if not ok]
    if failed:
        return False, f"Entry score {score}/7. " + " ".join(failed[:3])
    trigger_name = "EMA cross" if recent_cross else "pullback reclaim" if pullback_reclaim else "5-candle breakout"
    return True, f"BUY setup · {trigger_name} · score {score}/7 · trend, momentum and candle quality confirmed. Paper simulation only."


def strategy_signal(candles: list[dict[str, float]], ind: dict[str, list[float]]) -> tuple[str, str, float]:
    i = len(candles) - 1
    if i < 100:
        return "WAIT", "Need at least 100 closed candles before evaluating the strategy.", 50.0
    price = candles[i]["close"]
    fast, slow, trend = ind["ema12"][i], ind["ema26"][i], ind["ema50"][i]
    strength = ind["rsi14"][i]
    atr_value = ind["atr14"][i]
    setup, reason = entry_setup_at(candles, ind, i)
    if setup:
        return "BUY SETUP", reason, strength
    if price < trend * 0.995 and fast < slow * 0.995:
        return "DOWNTREND / WAIT", reason, strength
    if strength > 84 or (atr_value > 0 and (price - slow) / atr_value > 3.5):
        return "EXTENDED / WAIT", reason, strength
    if strength < 32:
        return "WEAK MOMENTUM", reason, strength
    return "WATCHING", reason, strength


class PaperAccount:
    """Persistent multi-crypto EUR paper account with strict entry/exit guardrails."""

    def __init__(self) -> None:
        self.initial = STARTING_BALANCE
        self.cash = STARTING_BALANCE
        self.position: dict[str, Any] | None = None
        self.trades: list[dict[str, Any]] = []
        self.bot_running = False
        self.max_risk_pct = 0.90
        self.max_position_pct = 25.0
        self.daily_loss_pct = 4.0
        self.fee_pct = 0.26
        self.slippage_pct = 0.05
        self.max_spread_pct = 0.25
        self.cooldown_candles = 3
        self.max_trades_per_day = 8
        self.max_consecutive_losses = 3
        self.last_processed_candle = 0.0
        self.last_exit_candle = 0.0
        self.last_processed_candles: dict[str, float] = {}
        self.last_exit_candles: dict[str, float] = {}
        self.consecutive_losses = 0
        self.daily_start_date = datetime.now().astimezone().date().isoformat()
        self.daily_start_equity = STARTING_BALANCE
        self.load()

    def load(self) -> None:
        if not STATE_FILE.exists():
            return
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("State file root is not an object")
            schema = int(d.get("schema_version", 1))
            self.initial = float(d.get("initial", STARTING_BALANCE))
            self.cash = float(d.get("cash", self.initial))
            self.position = d.get("position") if isinstance(d.get("position"), dict) else None
            raw_trades = d.get("trades", [])
            self.trades = [trade for trade in raw_trades[-500:] if isinstance(trade, dict)] if isinstance(raw_trades, list) else []
            self.bot_running = False  # Always restart paused for safety.
            self.max_risk_pct = float(d.get("max_risk_pct", self.max_risk_pct))
            self.max_position_pct = float(d.get("max_position_pct", self.max_position_pct))
            self.daily_loss_pct = float(d.get("daily_loss_pct", self.daily_loss_pct))
            self.fee_pct = float(d.get("fee_pct", self.fee_pct))
            self.slippage_pct = float(d.get("slippage_pct", self.slippage_pct))
            self.max_spread_pct = float(d.get("max_spread_pct", self.max_spread_pct))
            self.max_trades_per_day = int(d.get("max_trades_per_day", self.max_trades_per_day))
            self.last_processed_candle = float(d.get("last_processed_candle", 0))
            self.last_exit_candle = float(d.get("last_exit_candle", 0))
            self.consecutive_losses = int(d.get("consecutive_losses", 0))
            self.daily_start_date = str(d.get("daily_start_date", self.daily_start_date))
            self.daily_start_equity = float(d.get("daily_start_equity", self.cash))
            # Migrate the old low-activity settings to the requested aggressive
            # PAPER profile. Balance, open position and trade history are untouched.
            if schema < 2:
                today = datetime.now().astimezone().date().isoformat()
                if "daily_start_date" not in d or "daily_start_equity" not in d:
                    mark = float(self.position.get("last_price", self.position["entry"])) if self.position else 0.0
                    current_equity = self.cash + (float(self.position["qty"]) * mark if self.position else 0.0)
                    today_realized = sum(float(t.get("pnl", 0.0)) for t in self.trades
                                         if str(t.get("time", ""))[:10] == today)
                    open_unrealized = 0.0
                    if self.position:
                        open_unrealized = (float(self.position["qty"]) * mark
                                            - float(self.position["qty"]) * float(self.position["entry"])
                                            - float(self.position.get("entry_fee", 0.0)))
                    self.daily_start_date = today
                    self.daily_start_equity = max(1.0, current_equity - today_realized - open_unrealized)
                if "consecutive_losses" not in d:
                    streak = 0
                    for trade in reversed(self.trades):
                        pnl_value = float(trade.get("pnl", 0.0))
                        if pnl_value < 0:
                            streak += 1
                        else:
                            break
                    self.consecutive_losses = streak
            if schema < 3:
                self.max_risk_pct = 0.90
                self.max_position_pct = 25.0
                self.daily_loss_pct = 4.0
                self.max_spread_pct = 0.25
                self.cooldown_candles = 3
                self.max_trades_per_day = 8
                self.max_consecutive_losses = 3
            processed = d.get("last_processed_candles", {})
            exited = d.get("last_exit_candles", {})
            self.last_processed_candles = {str(k): float(v) for k, v in processed.items()} if isinstance(processed, dict) else {}
            self.last_exit_candles = {str(k): float(v) for k, v in exited.items()} if isinstance(exited, dict) else {}
            self.last_processed_candles.setdefault("BTC", self.last_processed_candle)
            self.last_exit_candles.setdefault("BTC", self.last_exit_candle)
            numeric = [self.initial, self.cash, self.max_risk_pct, self.max_position_pct,
                       self.daily_loss_pct, self.fee_pct, self.slippage_pct, self.max_spread_pct]
            if not all(math.isfinite(x) for x in numeric) or self.initial <= 0 or self.cash < 0:
                raise ValueError("Saved account has invalid numeric values")
            if self.position and (not finite_positive(self.position.get("qty")) or not finite_positive(self.position.get("entry"))):
                raise ValueError("Saved position is invalid")
            self.save()
        except Exception as exc:
            # Keep the original file for recovery; never overwrite it with a fresh account silently.
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            try:
                STATE_FILE.rename(STATE_FILE.with_name(f"state.corrupt-{stamp}.json"))
            except OSError:
                pass
            self.load_error = str(exc)

    def save(self) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            data = {
                "schema_version": STATE_SCHEMA_VERSION,
                "initial": self.initial, "cash": self.cash, "position": self.position,
                "trades": self.trades[-500:], "max_risk_pct": self.max_risk_pct,
                "max_position_pct": self.max_position_pct, "daily_loss_pct": self.daily_loss_pct,
                "fee_pct": self.fee_pct, "slippage_pct": self.slippage_pct,
                "max_spread_pct": self.max_spread_pct,
                "max_trades_per_day": self.max_trades_per_day,
                "last_processed_candle": self.last_processed_candle,
                "last_exit_candle": self.last_exit_candle,
                "last_processed_candles": self.last_processed_candles,
                "last_exit_candles": self.last_exit_candles,
                "consecutive_losses": self.consecutive_losses,
                "daily_start_date": self.daily_start_date,
                "daily_start_equity": self.daily_start_equity,
            }
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(STATE_FILE)
        except OSError:
            # The in-memory simulator continues; the UI still shows current session metrics.
            pass

    def equity(self, price: float) -> float:
        mark = price if finite_positive(price) else (float(self.position.get("last_price", self.position["entry"])) if self.position else 0.0)
        return self.cash + (self.position["qty"] * mark if self.position else 0.0)

    def _roll_daily_baseline(self, price: float | None = None) -> None:
        today = datetime.now().astimezone().date().isoformat()
        if self.daily_start_date != today:
            mark = price if finite_positive(price) else (float(self.position["last_price"]) if self.position else 0.0)
            self.daily_start_date = today
            self.daily_start_equity = max(0.0, self.equity(mark))
            self.consecutive_losses = 0
            self.save()

    def today_pnl(self, price: float | None = None) -> float:
        self._roll_daily_baseline(price)
        mark = price if finite_positive(price) else (float(self.position["last_price"]) if self.position else 0.0)
        return self.equity(mark) - self.daily_start_equity

    def daily_limit_hit(self, price: float | None = None) -> bool:
        baseline = max(self.daily_start_equity, 1.0)
        return self.today_pnl(price) <= -(baseline * self.daily_loss_pct / 100.0)

    def trades_today(self) -> int:
        today = datetime.now().astimezone().date().isoformat()
        closed = sum(1 for t in self.trades if str(t.get("time", ""))[:10] == today)
        opened_today = bool(self.position and str(self.position.get("opened", ""))[:10] == today)
        return closed + (1 if opened_today else 0)

    def cooldown_remaining(self, candles: list[dict[str, float]], asset_symbol: str = "BTC") -> int:
        last_exit = self.last_exit_candles.get(asset_symbol, self.last_exit_candle if asset_symbol == "BTC" else 0.0)
        if not last_exit or len(candles) < 2:
            return 0
        interval = max(1.0, candles[-1]["time"] - candles[-2]["time"])
        elapsed = max(0.0, candles[-1]["time"] - last_exit)
        return max(0, self.cooldown_candles - int(elapsed // interval))

    def open_position(self, price: float, atr_value: float, reason: str, spread_pct: float = 0.0,
                      candle_time: float = 0.0, asset_symbol: str = "BTC", asset_name: str = "Bitcoin") -> str:
        if self.position:
            return f"No entry: a virtual {self.position.get('asset_symbol', 'BTC')} position is already open."
        if not finite_positive(price) or not finite_positive(atr_value):
            return "No entry: invalid quote or volatility data."
        if not math.isfinite(spread_pct) or spread_pct < 0 or spread_pct > self.max_spread_pct:
            return f"No entry: spread {spread_pct:.3f}% exceeds the {self.max_spread_pct:.3f}% safety limit."
        if self.daily_limit_hit(price):
            return "No entry: daily mark-to-market loss limit reached."
        if self.trades_today() >= self.max_trades_per_day:
            return f"No entry: daily trade limit ({self.max_trades_per_day}) reached."
        if self.consecutive_losses >= self.max_consecutive_losses:
            return "No entry: consecutive-loss circuit breaker is active."

        equity = self.equity(price)
        # Short-timeframe risk distances include a minimum buffer so fees do not
        # dominate every trade. The target must still clear estimated round-trip
        # costs and provide enough reward relative to the stop.
        stop_distance = max(atr_value * 1.5, price * 0.0025)
        expected_target_distance = max(atr_value * 6.0, price * 0.018)
        stop = price - stop_distance
        if stop <= 0:
            return "No entry: calculated stop price is invalid."
        entry = price * (1 + self.slippage_pct / 100.0)
        fee_rate = self.fee_pct / 100.0
        slip_rate = self.slippage_pct / 100.0
        risk_cash = equity * (self.max_risk_pct / 100.0)
        # Include both-side fees and slippage in planned risk sizing.
        spread_rate = spread_pct / 100.0
        risk_per_btc = stop_distance + (entry + stop) * (fee_rate + slip_rate) + entry * spread_rate
        estimated_round_trip_cost = price * (2.0 * (self.fee_pct + self.slippage_pct) + spread_pct) / 100.0
        net_reward_distance = expected_target_distance - estimated_round_trip_cost
        net_risk_distance = stop_distance + estimated_round_trip_cost
        if net_reward_distance <= 0:
            return "No entry: target does not cover estimated round-trip costs."
        if net_reward_distance < net_risk_distance * 1.05:
            return "No entry: projected reward after costs is below 1.05× planned risk."
        if risk_per_btc <= 0:
            return "No entry: calculated risk per BTC is invalid."
        qty_by_risk = risk_cash / risk_per_btc
        qty_by_cap = (equity * (self.max_position_pct / 100.0)) / entry
        qty_by_cash = self.cash / (entry * (1 + fee_rate)) if self.cash > 0 else 0.0
        qty = min(qty_by_risk, qty_by_cap, qty_by_cash)
        if not finite_positive(qty):
            return "No entry: position size is zero or virtual cash is insufficient."
        cost = qty * entry
        entry_fee = cost * fee_rate
        if cost + entry_fee > self.cash + 1e-8:
            return "No entry: virtual cash check failed."
        take = entry + expected_target_distance
        self.cash -= cost + entry_fee
        self.position = {
            "asset_symbol": asset_symbol, "asset_name": asset_name,
            "qty": qty, "entry": entry, "stop": entry - stop_distance,
            "initial_stop": entry - stop_distance, "take": take, "high": entry,
            "entry_fee": entry_fee, "opened": now_iso(), "reason": reason,
            "last_price": price, "signal_candle": candle_time,
            "spread_pct_at_entry": spread_pct, "stop_distance": stop_distance,
        }
        self.save()
        return f"Paper BUY {asset_symbol} {qty:.6f} at €{format_market_price(entry)}; stop €{format_market_price(entry-stop_distance)}, target €{format_market_price(take)}."

    def close_position(self, price: float, reason: str, candle_time: float = 0.0) -> str:
        if not self.position:
            return "No open paper position."
        if not finite_positive(price):
            return "Close blocked: no valid executable quote is available."
        p = self.position
        exit_price = max(0.0, price * (1 - self.slippage_pct / 100.0))
        gross = p["qty"] * (exit_price - p["entry"])
        exit_fee = p["qty"] * exit_price * self.fee_pct / 100.0
        net = gross - exit_fee - p["entry_fee"]
        self.cash += p["qty"] * exit_price - exit_fee
        trade = {
            "time": now_iso(), "side": "SELL", "asset_symbol": p.get("asset_symbol", "BTC"),
            "asset_name": p.get("asset_name", "Bitcoin"), "qty": p["qty"],
            "entry": p["entry"], "exit": exit_price, "pnl": net,
            "gross_pnl": gross, "entry_fee": p["entry_fee"], "exit_fee": exit_fee,
            "total_fees": p["entry_fee"] + exit_fee, "reason": reason,
            "entry_reason": p.get("reason", ""), "opened": p.get("opened", ""),
            "spread_pct_at_entry": p.get("spread_pct_at_entry", 0.0),
            "exit_candle": candle_time or self.last_processed_candle,
        }
        self.trades.append(trade)
        self.position = None
        self.last_exit_candle = candle_time or self.last_processed_candle
        asset_symbol = str(p.get("asset_symbol", "BTC"))
        self.last_exit_candles[asset_symbol] = self.last_exit_candle
        if net < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0
        self.save()
        return f"Paper SELL {p.get('asset_symbol', 'BTC')} at €{format_market_price(exit_price)} · net P/L {fmt_eur(net)} · {reason}."

    def _check_daily_circuit_breaker(self, bid_price: float, candle_time: float) -> str | None:
        if self.position and self.daily_limit_hit(bid_price):
            msg = self.close_position(bid_price, "Daily equity-loss circuit breaker", candle_time)
            self.bot_running = False
            self.save()
            return msg + " Bot paused automatically."
        if self.daily_limit_hit(bid_price):
            self.bot_running = False
            self.save()
            return "Daily mark-to-market loss limit reached. Bot paused automatically."
        return None

    def evaluate(self, price: float, candle: dict[str, float], ind: dict[str, list[float]],
                 candles: list[dict[str, float]], bid: float | None = None,
                 ask: float | None = None, spread_pct: float | None = None,
                 asset_symbol: str = "BTC", asset_name: str = "Bitcoin") -> str | None:
        if not candles or not finite_positive(price):
            return None
        # One open position at a time: the scanner can choose any supported coin,
        # but it will not stack correlated altcoin risk on the same virtual cash.
        if self.position and self.position.get("asset_symbol", "BTC") != asset_symbol:
            return None
        bid_price = bid if finite_positive(bid) else price
        ask_price = ask if finite_positive(ask) else price
        observed_spread = spread_pct if spread_pct is not None else max(0.0, (ask_price - bid_price) / price * 100.0)
        candle_time = candles[-1]["time"]

        if self.position:
            self.position["last_price"] = bid_price
            if bid_price <= self.position["stop"]:
                return self.close_position(bid_price, "Live quote crossed protective stop", candle_time)
            if bid_price >= self.position["take"]:
                return self.close_position(bid_price, "Live quote crossed profit target", candle_time)
            breaker = self._check_daily_circuit_breaker(bid_price, candle_time)
            if breaker:
                return breaker

        processed_time = self.last_processed_candles.get(asset_symbol, self.last_processed_candle if asset_symbol == "BTC" else 0.0)
        if candle_time <= processed_time:
            return None
        if not self.position and not self.bot_running:
            return None
        self.last_processed_candles[asset_symbol] = candle_time
        if asset_symbol == "BTC":
            self.last_processed_candle = candle_time

        msg = None
        i = len(candles) - 1
        if self.position:
            p = self.position
            stop_before_bar = float(p["stop"])
            take_before_bar = float(p["take"])
            bar_open, bar_low, bar_high = candle["open"], candle["low"], candle["high"]
            if bar_open <= stop_before_bar:
                msg = self.close_position(bar_open, "Gap through protective stop", candle_time)
            elif bar_low <= stop_before_bar:
                msg = self.close_position(stop_before_bar, "Protective stop (intrabar; conservative fill)", candle_time)
            elif bar_open >= take_before_bar:
                msg = self.close_position(bar_open, "Gap through profit target", candle_time)
            elif bar_high >= take_before_bar:
                msg = self.close_position(take_before_bar, "Profit target (intrabar)", candle_time)
            else:
                sig, _why, _ = strategy_signal(candles, ind)
                if sig == "DEFENSIVE":
                    msg = self.close_position(bid_price, "Trend structure invalidated", candle_time)
                else:
                    p["high"] = max(float(p.get("high", p["entry"])), bar_high)
                    atr_value = ind["atr14"][i]
                    if finite_positive(atr_value):
                        p["stop"] = max(stop_before_bar, p["high"] - 2.5 * atr_value)
                    p["last_price"] = bid_price
        elif self.bot_running:
            breaker = self._check_daily_circuit_breaker(bid_price, candle_time)
            if breaker:
                msg = breaker
            elif self.trades_today() >= self.max_trades_per_day:
                self.bot_running = False
                msg = f"Daily trade limit ({self.max_trades_per_day}) reached. Bot paused automatically."
            elif self.consecutive_losses >= self.max_consecutive_losses:
                self.bot_running = False
                msg = "Consecutive-loss circuit breaker reached. Bot paused automatically."
            else:
                remaining = self.cooldown_remaining(candles, asset_symbol)
                setup, why = entry_setup_at(candles, ind, i)
                if remaining > 0:
                    msg = f"{asset_symbol} entry blocked by re-entry cooldown ({remaining} candle(s) remaining)."
                elif setup:
                    msg = self.open_position(ask_price, ind["atr14"][i], why, observed_spread,
                                             candle_time, asset_symbol, asset_name)
                elif observed_spread > self.max_spread_pct:
                    msg = f"{asset_symbol} entry blocked: spread {observed_spread:.3f}% is wider than the safety limit."
        self.save()
        return msg



class CandleChart(tk.Canvas):
    def __init__(self, master: tk.Widget, **kwargs: Any) -> None:
        super().__init__(master, bg=PANEL2, highlightthickness=0, **kwargs)
        self.candles: list[dict[str, float]] = []
        self.ind: dict[str, list[float]] = {}
        self.position: dict[str, Any] | None = None
        self.symbol = "BTC"
        self.bind("<Configure>", lambda _e: self.draw())

    def set_data(self, candles: list[dict[str, float]], ind: dict[str, list[float]],
                 position: dict[str, Any] | None = None, symbol: str = "BTC") -> None:
        self.candles, self.ind = candles, ind
        self.position, self.symbol = position, symbol
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        w, h = max(240, self.winfo_width()), max(170, self.winfo_height())
        left, right, top = 62, w - 16, 16
        price_bottom = h - 82
        volume_top, volume_bottom = h - 68, h - 32
        chart_h = max(40, price_bottom - top)
        if len(self.candles) < 3:
            self.create_text(w / 2, h / 2, text="Waiting for live 1-minute candles…", fill=MUTED)
            return

        data = self.candles[-90:]
        highs = [float(c["high"]) for c in data]
        lows = [float(c["low"]) for c in data]
        hi, lo = max(highs), min(lows)
        price_span = max(hi - lo, max(abs(hi), 1.0) * 0.0002)
        pad = max(price_span * 0.10, abs(hi) * 0.00005)
        hi += pad
        lo = max(0.0, lo - pad)
        if hi <= lo:
            hi = lo + max(0.000001, abs(hi) * 0.001)

        def y(value: float) -> float:
            return top + (hi - value) / (hi - lo) * chart_h

        first_time, last_time = float(data[0]["time"]), float(data[-1]["time"])
        time_span = max(1.0, last_time - first_time)
        def x_for(candle: dict[str, float]) -> float:
            return left + (float(candle["time"]) - first_time) / time_span * (right - left)

        tick = max(abs((hi + lo) / 2), 0.0000001)
        base_decimals = 2 if tick >= 1000 else 3 if tick >= 10 else 4 if tick >= 1 else 5 if tick >= 0.01 else 7
        tick_spacing = max((hi - lo) / 4.0, 1e-12)
        spacing_decimals = max(0, min(8, int(math.ceil(-math.log10(tick_spacing))) + 1))
        decimals = max(base_decimals, spacing_decimals)
        self.create_text(left, 7, anchor="nw", text=f"{self.symbol}/EUR · KRAKEN 1M", fill=MUTED,
                         font=("TkDefaultFont", 7, "bold"))
        for j in range(5):
            yy = top + chart_h * j / 4
            value = hi - (hi - lo) * j / 4
            self.create_line(left, yy, right, yy, fill=BORDER, dash=(2, 4))
            self.create_text(left - 8, yy, anchor="e", text=f"{value:,.{decimals}f}",
                             fill=MUTED, font=("TkDefaultFont", 8))

        deltas = [x_for(data[k]) - x_for(data[k - 1]) for k in range(1, len(data))]
        positive_deltas = sorted(d for d in deltas if d > 0)
        median_step = positive_deltas[len(positive_deltas) // 2] if positive_deltas else (right - left) / 90
        body_w = max(2.0, min(9.0, median_step * 0.62))
        volume_max = max((float(c.get("volume", 0.0)) for c in data), default=0.0)
        volume_max = max(volume_max, 1e-12)
        self.create_text(left, volume_top - 3, anchor="sw", text="VOLUME", fill=MUTED,
                         font=("TkDefaultFont", 7, "bold"))
        for candle in data:
            x = x_for(candle)
            up = float(candle["close"]) >= float(candle["open"])
            color = GREEN if up else RED
            wick_top, wick_bottom = y(float(candle["high"])), y(float(candle["low"]))
            self.create_line(x, wick_top, x, wick_bottom, fill=color, width=1)
            y_open, y_close = y(float(candle["open"])), y(float(candle["close"]))
            body_top = min(y_open, y_close)
            body_bottom = max(y_open, y_close)
            if body_bottom - body_top < 2.0:
                body_bottom = body_top + 2.0
            self.create_rectangle(x - body_w / 2, body_top, x + body_w / 2,
                                  body_bottom, fill=color, outline=color)
            vol = max(0.0, float(candle.get("volume", 0.0)))
            vol_height = (vol / volume_max) * (volume_bottom - volume_top - 4)
            if vol_height > 0:
                self.create_rectangle(x - body_w / 2, volume_bottom - vol_height,
                                      x + body_w / 2, volume_bottom,
                                      fill=("#245b48" if up else "#653b3e"), outline="")

        start = len(self.candles) - len(data)
        for key, color in (("ema12", BLUE), ("ema26", AMBER), ("ema50", GREEN)):
            values = self.ind.get(key, [])[start:]
            if len(values) == len(data):
                points: list[float] = []
                for candle, value in zip(data, values):
                    points.extend([x_for(candle), y(float(value))])
                if len(points) >= 4:
                    self.create_line(*points, fill=color, width=1.5, smooth=False)

        if self.position and self.position.get("asset_symbol", self.symbol) == self.symbol:
            for key, color, label in (("entry", CYAN, "ENTRY"), ("stop", RED, "STOP"), ("take", GREEN, "TARGET")):
                level = self.position.get(key)
                if finite_positive(level) and lo <= float(level) <= hi:
                    yy = y(float(level))
                    self.create_line(left, yy, right, yy, fill=color, dash=(4, 3), width=1)
                    self.create_text(right - 3, yy - 8, anchor="e", text=label,
                                     fill=color, font=("TkDefaultFont", 7, "bold"))

        last_close = float(data[-1]["close"])
        self.create_line(left, y(last_close), right, y(last_close), fill=CYAN, dash=(2, 3), width=1)
        first_label = datetime.fromtimestamp(first_time).strftime("%d %b %H:%M")
        last_label = datetime.fromtimestamp(last_time).strftime("%d %b %H:%M")
        self.create_text(left, h - 12, anchor="w", text=first_label, fill=MUTED,
                         font=("TkDefaultFont", 8))
        self.create_text(right, h - 12, anchor="e", text=last_label, fill=MUTED,
                         font=("TkDefaultFont", 8))


class EquityChart(tk.Canvas):
    def __init__(self, master: tk.Widget, **kwargs: Any) -> None:
        super().__init__(master, bg=PANEL2, highlightthickness=0, **kwargs)
        self.values: list[float] = []
        self.bind("<Configure>", lambda _e: self.draw())

    def set_values(self, values: list[float]) -> None:
        self.values = values
        self.draw()

    def draw(self) -> None:
        self.delete("all")
        w, h = max(200, self.winfo_width()), max(120, self.winfo_height())
        self.create_text(12, 10, anchor="nw", text="PAPER EQUITY", fill=MUTED, font=("TkDefaultFont", 8, "bold"))
        if len(self.values) < 2:
            self.create_text(w/2, h/2, text="Trades will build the equity curve", fill=MUTED)
            return
        vals = self.values[-120:]
        lo, hi = min(vals), max(vals)
        spread = max(hi-lo, max(abs(hi), 1)*0.001)
        pts = []
        for i, v in enumerate(vals):
            x = 14 + i * (w-28) / max(1, len(vals)-1)
            y = h-18 - (v-lo)/spread * (h-48)
            pts.extend([x,y])
        self.create_line(*pts, fill=BLUE, width=2, smooth=True)
        self.create_text(12, h-8, anchor="sw", text=fmt_eur(lo), fill=MUTED, font=("TkDefaultFont", 8))
        self.create_text(w-12, h-8, anchor="se", text=fmt_eur(hi), fill=MUTED, font=("TkDefaultFont", 8))


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__(className="KingSealBTC-PaperLab")
        self.title(f"{APP_NAME} v{APP_VERSION}")
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        win_w = min(1360, max(1080, screen_w - 48))
        win_h = min(860, max(650, screen_h - 72))
        self.geometry(f"{win_w}x{win_h}+{max(0, (screen_w-win_w)//2)}+{max(0, (screen_h-win_h)//2)}")
        self.minsize(min(1080, screen_w), min(650, screen_h))
        self.configure(bg=BG)
        try:
            icon_file = Path(__file__).with_name("kingseal-btc-paperlab.png")
            if icon_file.is_file():
                self.iconphoto(True, tk.PhotoImage(file=str(icon_file)))
        except tk.TclError:
            pass
        self.account = PaperAccount()
        self.interval_name = "1m"
        self.selected_asset = "BTC"
        self.market_data: dict[str, dict[str, Any]] = {}
        self.current_prices: dict[str, float] = {}
        self.ticker: dict[str, Any] = {}
        self.candles: list[dict[str, float]] = []
        self.ind: dict[str, list[float]] = {}
        self.last_update = 0.0
        self.fetching = False
        self.feed_status = "CONNECTING"
        self.feed_error = ""
        self.backtest_result: dict[str, Any] | None = None
        self.app_config = load_app_config()
        self.update_repo = str(self.app_config.get("update_repo") or DEFAULT_UPDATE_REPO).strip()
        if self.app_config.get("update_repo") != self.update_repo:
            self.app_config["update_repo"] = self.update_repo
            try:
                save_app_config(self.app_config)
            except OSError:
                pass
        self.latest_release: dict[str, Any] | None = None
        self.latest_release_repo = self.update_repo
        self.update_checking = False
        self.nav_buttons: dict[str, tk.Button] = {}
        self.pages: dict[str, tk.Frame] = {}
        self.current_page = "Dashboard"
        self._setup_style()
        self._build_shell()
        self.show_page("Dashboard")
        if hasattr(self.account, "load_error"):
            self.after(500, lambda: messagebox.showwarning("Saved simulator state could not be loaded", f"A damaged state file was preserved for recovery. A fresh virtual account was loaded. Details: {self.account.load_error}"))
        self.refresh_market()
        self.after(POLL_SECONDS * 1000, self.periodic_refresh)
        self.after(3500, self.check_updates_silent)
        self.after(6 * 60 * 60 * 1000, self.periodic_update_check)

    def _setup_style(self) -> None:
        # Prefer an installed modern sans font. macOS SF fonts are not redistributed;
        # on Linux we fall back cleanly to Inter, DejaVu Sans or the Tk default.
        try:
            from tkinter import font as tkfont
            installed = {name.casefold(): name for name in tkfont.families(self)}
            fallback_family = tkfont.nametofont("TkDefaultFont").cget("family")
            family = next((installed[name.casefold()] for name in
                           ("SF Pro Text", "SF Pro Display", "Inter", "DejaVu Sans", "Liberation Sans")
                           if name.casefold() in installed), fallback_family)
            for font_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
                try:
                    tkfont.nametofont(font_name).configure(family=family)
                except tk.TclError:
                    pass
        except Exception:
            family = "TkDefaultFont"

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TCombobox", fieldbackground=PANEL2, background=PANEL,
                        foreground=TEXT, arrowcolor=CYAN, bordercolor=BORDER,
                        lightcolor=GLASS_HIGHLIGHT, darkcolor=BG, padding=8,
                        font=(family, 10))
        style.map("TCombobox", fieldbackground=[("readonly", PANEL2)],
                  foreground=[("readonly", TEXT)], selectbackground=[("readonly", "#31445f")])
        style.configure("Treeview", background=PANEL2, fieldbackground=PANEL2,
                        foreground=TEXT, rowheight=34, borderwidth=0,
                        font=(family, 9), relief="flat")
        style.configure("Treeview.Heading", background="#252832", foreground=CYAN,
                        relief="flat", padding=(11, 10), font=(family, 9, "bold"))
        style.map("Treeview", background=[("selected", "#31445f")],
                  foreground=[("selected", "#ffffff")])
        style.configure("Vertical.TScrollbar", background="#343a46", troughcolor=BG,
                        bordercolor=BG, arrowcolor=CYAN, relief="flat", width=11)
        style.map("Vertical.TScrollbar", background=[("active", "#566171")])
        style.configure("Horizontal.TScrollbar", background="#343a46", troughcolor=BG,
                        bordercolor=BG, arrowcolor=CYAN, relief="flat", width=11)

    def _build_shell(self) -> None:
        shell = tk.Frame(self, bg=BG)
        shell.pack(fill="both", expand=True)

        # macOS-inspired in-app title strip with working close / minimise / zoom controls.
        # The normal Linux window decorations remain enabled for reliable window-manager behavior.
        chrome = tk.Frame(shell, bg="#1b1d23", height=40,
                          highlightbackground="#30343e", highlightthickness=1)
        chrome.pack(side="top", fill="x")
        chrome.pack_propagate(False)
        traffic = tk.Frame(chrome, bg="#1b1d23")
        traffic.pack(side="left", padx=(15, 8))

        def _add_window_light(color: str, action: Any) -> None:
            dot = tk.Canvas(traffic, width=14, height=14, bg="#1b1d23",
                            highlightthickness=0, cursor="hand2")
            oval = dot.create_oval(1, 1, 13, 13, fill=color, outline=color)
            dot.pack(side="left", padx=(0, 7))
            dot.bind("<Button-1>", lambda _event: action())
            dot.bind("<Enter>", lambda _event: dot.itemconfigure(oval, outline="#ffffff"))
            dot.bind("<Leave>", lambda _event: dot.itemconfigure(oval, outline=color))

        def _toggle_zoom() -> None:
            if getattr(self, "_mac_zoomed", False):
                previous = getattr(self, "_mac_previous_geometry", "")
                if previous:
                    self.geometry(previous)
                self._mac_zoomed = False
            else:
                self._mac_previous_geometry = self.geometry()
                sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
                self.geometry(f"{sw}x{max(600, sh - 34)}+0+28")
                self._mac_zoomed = True

        _add_window_light("#ff5f57", self.destroy)
        _add_window_light("#febc2e", self.iconify)
        _add_window_light("#28c840", _toggle_zoom)
        tk.Label(chrome, text=f"{APP_NAME}", bg="#1b1d23", fg="#e7e9ef",
                 font=("TkDefaultFont", 9, "bold")).place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(chrome, text=f"v{APP_VERSION}   ·   PAPER ONLY", bg="#1b1d23", fg="#a8afbd",
                 font=("TkDefaultFont", 8, "bold")).pack(side="right", padx=16)

        sidebar = tk.Frame(shell, bg="#111319", width=218,
                           highlightbackground="#172d44", highlightthickness=1)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        brand = tk.Frame(sidebar, bg="#111319")
        brand.pack(fill="x", padx=17, pady=(22, 28))
        logo = tk.Label(brand, text="KS", bg="#2d3b50", fg=CYAN,
                        font=("TkDefaultFont", 17, "bold"), width=3, height=2,
                        highlightbackground="#667b98", highlightthickness=1)
        logo.pack(side="left", padx=(0, 11))
        btxt = tk.Frame(brand, bg="#111319")
        btxt.pack(side="left", fill="y")
        tk.Label(btxt, text="KINGSEAL", bg="#111319", fg=TEXT,
                 font=("TkDefaultFont", 11, "bold")).pack(anchor="w", pady=(5, 0))
        tk.Label(btxt, text="CRYPTO PAPERLAB", bg="#111319", fg=BLUE,
                 font=("TkDefaultFont", 8, "bold")).pack(anchor="w", pady=(2, 0))
        tk.Frame(sidebar, bg="#303640", height=1).pack(fill="x", padx=16, pady=(0, 16))
        tk.Label(sidebar, text="WORKSPACE", bg="#111319", fg="#8e95a3",
                 font=("TkDefaultFont", 8, "bold")).pack(anchor="w", padx=19, pady=(0, 9))
        for name, icon in [("Dashboard", "◫"), ("Paper Trader", "◎"),
                           ("Backtest Lab", "⌁"), ("Knowledge Base", "▤"), ("Settings", "⚙")]:
            btn = tk.Button(sidebar, text=f"{icon}   {name}", anchor="w", padx=16, pady=12,
                            relief="flat", bd=0, bg="#191b22", fg=MUTED,
                            activebackground="#1c3854", activeforeground=TEXT,
                            highlightthickness=1, highlightbackground="#172b40",
                            font=("TkDefaultFont", 10), cursor="hand2",
                            command=lambda n=name: self.show_page(n))
            btn.pack(fill="x", padx=10, pady=3)
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg="#28313f") if b.cget("bg") != "#2a3749" else None)
            btn.bind("<Leave>", lambda _e, b=btn, n=name: b.configure(bg="#2a3749" if self.current_page == n else "#191b22"))
            self.nav_buttons[name] = btn
        spacer = tk.Frame(sidebar, bg="#111319")
        spacer.pack(fill="both", expand=True)
        tk.Frame(sidebar, bg="#303640", height=1).pack(fill="x", padx=16, pady=(0, 12))
        tk.Label(sidebar, text="SIX EUR CRYPTO MARKETS  ·  PAPER MODE\nNO REAL ORDERS  ·  NO API KEY",
                 bg="#111319", fg="#7693b2", justify="left",
                 font=("TkDefaultFont", 8, "bold")).pack(anchor="w", padx=18, pady=(0, 20))

        main = tk.Frame(shell, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        header = tk.Frame(main, bg=BG, height=76)
        header.pack(fill="x", padx=24, pady=(13, 5))
        header.pack_propagate(False)
        title_wrap = tk.Frame(header, bg=BG)
        title_wrap.pack(side="left", fill="y")
        self.page_title = tk.Label(title_wrap, text="Dashboard", bg=BG, fg=TEXT,
                                   font=("TkDefaultFont", 20, "bold"))
        self.page_title.pack(anchor="w", pady=(8, 0))
        tk.Label(title_wrap, text="MULTI-CRYPTO / EUR  ·  MARKET INTELLIGENCE WORKSPACE",
                 bg=BG, fg="#8e95a3", font=("TkDefaultFont", 8, "bold")).pack(anchor="w", pady=(2, 0))
        self.header_status = tk.Label(header, text="● CONNECTING", bg=BG, fg=AMBER,
                                      font=("TkDefaultFont", 9, "bold"))
        self.header_status.pack(side="right", padx=(12, 0), pady=(16, 0))
        self.refresh_btn = self._button(header, "↻  Refresh", self.refresh_market, compact=True)
        self.refresh_btn.pack(side="right", padx=6, pady=(10, 0))
        self.bot_btn = self._button(header, "▶  Start paper bot", self.toggle_bot, compact=True, primary=True)
        self.bot_btn.pack(side="right", padx=6, pady=(10, 0))
        tk.Frame(main, bg="#303640", height=1).pack(fill="x", padx=24, pady=(0, 8))

        self.update_banner = tk.Frame(main, bg="#30271d", highlightbackground=AMBER, highlightthickness=1)
        self.update_banner_label = tk.Label(self.update_banner,
            text="THIS APP IS AN OLDER VERSION. PLEASE UPDATE.", bg="#30271d", fg=AMBER,
            font=("TkDefaultFont", 9, "bold"))
        self.update_banner_label.pack(side="left", padx=14, pady=9)
        self.update_banner_button = self._button(self.update_banner, "Update now", self.install_update,
                                                  compact=True, primary=True)
        self.update_banner_button.pack(side="right", padx=9, pady=5)
        self.update_banner.pack_forget()

        # All workspace pages live in one vertical scroll area. This is important
        # on 1366x768 laptops: lower Settings controls remain reachable by wheel/touchpad.
        self.content_view = tk.Frame(main, bg=BG)
        self.content_view.pack(fill="both", expand=True, padx=(24, 12), pady=(5, 13))
        self.content_canvas = tk.Canvas(self.content_view, bg=BG, highlightthickness=0,
                                        borderwidth=0, yscrollincrement=24)
        self.content_scrollbar = ttk.Scrollbar(self.content_view, orient="vertical",
                                               command=self.content_canvas.yview)
        self.content_canvas.configure(yscrollcommand=self.content_scrollbar.set)
        self.content_scrollbar.pack(side="right", fill="y", padx=(5, 0))
        self.content_canvas.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.content_canvas, bg=BG)
        self.content_window = self.content_canvas.create_window((0, 0), window=self.content,
                                                                 anchor="nw")
        self.content.bind("<Configure>", self._sync_scroll_region)
        self.content_canvas.bind("<Configure>", self._fit_scroll_width)
        self.bind_all("<MouseWheel>", self._on_mousewheel, add="+")
        self.bind_all("<Button-4>", self._on_mousewheel, add="+")
        self.bind_all("<Button-5>", self._on_mousewheel, add="+")
        self.bind_all("<Prior>", lambda _e: self.content_canvas.yview_scroll(-1, "pages"), add="+")
        self.bind_all("<Next>", lambda _e: self.content_canvas.yview_scroll(1, "pages"), add="+")
        self._build_pages()

    def _sync_scroll_region(self, _event: Any = None) -> None:
        if hasattr(self, "content_canvas"):
            self.content_canvas.configure(scrollregion=self.content_canvas.bbox("all"))

    def _fit_scroll_width(self, event: Any) -> None:
        if hasattr(self, "content_window"):
            self.content_canvas.itemconfigure(self.content_window, width=event.width)

    def _on_mousewheel(self, event: Any) -> str:
        if getattr(event, "num", None) == 4:
            units = -3
        elif getattr(event, "num", None) == 5:
            units = 3
        else:
            units = -1 * int(event.delta / 120) if event.delta else 0
            if units == 0 and event.delta:
                units = -1 if event.delta > 0 else 1
        if units:
            self.content_canvas.yview_scroll(units * 2, "units")
        return "break"

    def _button(self, parent: tk.Widget, text: str, command: Any, compact: bool = False, primary: bool = False) -> tk.Button:
        bg = "#3978c8" if primary else "#252832"
        hover = "#4b8be0" if primary else "#343945"
        fg = "#ffffff" if primary else CYAN
        button = tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                           activebackground=hover, activeforeground="white",
                           relief="flat", bd=0, padx=15 if compact else 19,
                           pady=8 if compact else 11, highlightthickness=1,
                           highlightbackground="#46505f", highlightcolor=CYAN,
                           font=("TkDefaultFont", 9, "bold"), cursor="hand2")
        button.bind("<Enter>", lambda _e: button.configure(bg=hover))
        button.bind("<Leave>", lambda _e: button.configure(bg=bg))
        return button

    def _card(self, parent: tk.Widget, title: str, value: str = "—", sub: str = "") -> tuple[tk.Frame, tk.Label, tk.Label]:
        frame = tk.Frame(parent, bg=PANEL, highlightbackground="#333945", highlightthickness=1)
        tk.Label(frame, text=title.upper(), bg=PANEL, fg=MUTED,
                 font=("TkDefaultFont", 8, "bold")).pack(anchor="w", padx=16, pady=(13, 5))
        val = tk.Label(frame, text=value, bg=PANEL, fg=TEXT,
                       font=("TkDefaultFont", 19, "bold"))
        val.pack(anchor="w", padx=16)
        sublabel = tk.Label(frame, text=sub, bg=PANEL, fg=MUTED,
                            font=("TkDefaultFont", 8))
        sublabel.pack(anchor="w", padx=16, pady=(3, 13))
        return frame, val, sublabel

    def _build_pages(self) -> None:
        self._build_dashboard()
        self._build_paper_page()
        self._build_backtest_page()
        self._build_knowledge_page()
        self._build_settings_page()

    def _build_dashboard(self) -> None:
        page = tk.Frame(self.content, bg=BG); self.pages["Dashboard"] = page
        cards = tk.Frame(page, bg=BG); cards.pack(fill="x", pady=(0,12))
        self.price_card, self.price_value, self.price_sub = self._card(cards, "CRYPTO / EUR last price", "Waiting…", "Public Kraken market data")
        self.price_card.pack(side="left", fill="x", expand=True, padx=(0,8))
        self.change_card, self.change_value, self.change_sub = self._card(cards, "24h change", "—", "Based on Kraken ticker")
        self.change_card.pack(side="left", fill="x", expand=True, padx=4)
        self.equity_card, self.equity_value, self.equity_sub = self._card(cards, "Paper equity", fmt_eur(self.account.initial), "Virtual balance · no real funds")
        self.equity_card.pack(side="left", fill="x", expand=True, padx=4)
        self.pnl_card, self.pnl_value, self.pnl_sub = self._card(cards, "Paper P/L", fmt_eur(0), "Net of simulated costs")
        self.pnl_card.pack(side="left", fill="x", expand=True, padx=(8,0))
        mid = tk.Frame(page, bg=BG); mid.pack(fill="both", expand=True)
        chart_panel = tk.Frame(mid, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); chart_panel.pack(side="left", fill="both", expand=True, padx=(0,10))
        chart_head = tk.Frame(chart_panel, bg=PANEL); chart_head.pack(fill="x", padx=14, pady=(11,6))
        self.chart_title = tk.Label(chart_head, text="LIVE BTC/EUR CHART", bg=PANEL, fg=TEXT, font=("TkDefaultFont", 10, "bold")); self.chart_title.pack(side="left")
        self.interval_var = tk.StringVar(value=self.interval_name)
        interval_box = ttk.Combobox(chart_head, textvariable=self.interval_var, values=["1m"], width=5, state="readonly")
        interval_box.pack(side="right"); interval_box.bind("<<ComboboxSelected>>", self.change_interval)
        self.chart = CandleChart(chart_panel, height=360); self.chart.pack(fill="both", expand=True, padx=10, pady=(0,10))
        right = tk.Frame(mid, bg=BG, width=250); right.pack(side="right", fill="y"); right.pack_propagate(False)
        signal_panel = tk.Frame(right, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); signal_panel.pack(fill="x", pady=(0,10))
        tk.Label(signal_panel, text="BOT MARKET READ", bg=PANEL, fg=MUTED, font=("TkDefaultFont", 8, "bold")).pack(anchor="w", padx=13, pady=(12,5))
        self.signal_value = tk.Label(signal_panel, text="WAITING", bg=PANEL, fg=AMBER, font=("TkDefaultFont", 16, "bold")); self.signal_value.pack(anchor="w", padx=13)
        self.signal_reason = tk.Label(signal_panel, text="Waiting for enough real candles…", bg=PANEL, fg=MUTED, justify="left", wraplength=215, font=("TkDefaultFont", 9)); self.signal_reason.pack(anchor="w", padx=13, pady=(5,12))
        metrics = tk.Frame(right, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); metrics.pack(fill="x", pady=(0,10))
        tk.Label(metrics, text="INDICATORS", bg=PANEL, fg=MUTED, font=("TkDefaultFont", 8, "bold")).pack(anchor="w", padx=13, pady=(12,7))
        self.metric_labels = {}
        for key in ["EMA 12", "EMA 26", "EMA 50", "RSI 14", "ATR 14", "ATR %", "ADX 14", "MACD hist"]:
            row = tk.Frame(metrics, bg=PANEL); row.pack(fill="x", padx=13, pady=3)
            tk.Label(row, text=key, bg=PANEL, fg=MUTED, font=("TkDefaultFont", 8)).pack(side="left")
            v = tk.Label(row, text="—", bg=PANEL, fg=TEXT, font=("TkDefaultFont", 8, "bold")); v.pack(side="right")
            self.metric_labels[key] = v
        tk.Label(metrics, text="Calculated from closed candles", bg=PANEL, fg="#627b98", font=("TkDefaultFont", 7)).pack(anchor="w", padx=13, pady=(6,11))
        risk = tk.Frame(right, bg="#1b1a17", highlightbackground="#4d3b20", highlightthickness=1); risk.pack(fill="x")
        tk.Label(risk, text="RISK STATUS", bg="#1b1a17", fg=AMBER, font=("TkDefaultFont", 8, "bold")).pack(anchor="w", padx=13, pady=(11,5))
        self.risk_text = tk.Label(risk, text="Awaiting market data", bg="#1b1a17", fg="#e5cda9", justify="left", wraplength=215, font=("TkDefaultFont", 8)); self.risk_text.pack(anchor="w", padx=13, pady=(0,11))
        scanner_panel = tk.Frame(page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        scanner_panel.pack(fill="x", pady=(12, 0))
        scanner_head = tk.Frame(scanner_panel, bg=PANEL); scanner_head.pack(fill="x", padx=14, pady=(10, 4))
        tk.Label(scanner_head, text="MULTI-CRYPTO MARKET SCANNER", bg=PANEL, fg=TEXT,
                 font=("TkDefaultFont", 9, "bold")).pack(side="left")
        self.scanner_status = tk.Label(scanner_head, text="Waiting for Kraken markets…", bg=PANEL, fg=MUTED,
                                       font=("TkDefaultFont", 8)); self.scanner_status.pack(side="right")
        self.watchlist_tree = ttk.Treeview(scanner_panel,
            columns=("coin", "price", "change", "signal", "score", "position"),
            show="headings", height=6)
        for col, title, width in [("coin", "Asset", 115), ("price", "Price EUR", 130),
                                  ("change", "24h", 85), ("signal", "Signal", 145),
                                  ("score", "Setup", 90), ("position", "Paper position", 125)]:
            self.watchlist_tree.heading(col, text=title)
            self.watchlist_tree.column(col, width=width, anchor="w")
        self.watchlist_tree.pack(fill="x", padx=10, pady=(0, 10))
        self.watchlist_tree.bind("<<TreeviewSelect>>", self.select_watchlist_asset)

        bottom = tk.Frame(page, bg=BG); bottom.pack(fill="x", pady=(12,0))
        logpanel = tk.Frame(bottom, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); logpanel.pack(fill="x")
        head = tk.Frame(logpanel, bg=PANEL); head.pack(fill="x", padx=13, pady=(10,4))
        tk.Label(head, text="BOT ACTIVITY", bg=PANEL, fg=TEXT, font=("TkDefaultFont", 9, "bold")).pack(side="left")
        self.activity_text = tk.Label(logpanel, text="No paper trades yet. Start the paper bot to let it evaluate live BTC/EUR data.", bg=PANEL, fg=MUTED, anchor="w", justify="left", font=("TkDefaultFont", 8))
        self.activity_text.pack(fill="x", padx=13, pady=(0,11))

    def _build_paper_page(self) -> None:
        page = tk.Frame(self.content, bg=BG); self.pages["Paper Trader"] = page
        intro = tk.Label(page, text="SIMULATED EXECUTION ONLY  ·  Scans six real EUR crypto markets. No exchange orders can be sent.", bg=BG, fg=CYAN, font=("TkDefaultFont", 9, "bold")); intro.pack(anchor="w", pady=(0,12))
        cards = tk.Frame(page, bg=BG); cards.pack(fill="x")
        self.paper_cash_card, self.paper_cash_value, self.paper_cash_sub = self._card(cards, "Available virtual cash", fmt_eur(self.account.cash), "Spendable simulator balance")
        self.paper_cash_card.pack(side="left", fill="x", expand=True, padx=(0,8))
        self.paper_position_card, self.paper_position_value, self.paper_position_sub = self._card(cards, "Open crypto position", "None", "Long-only · no leverage")
        self.paper_position_card.pack(side="left", fill="x", expand=True, padx=4)
        self.paper_day_card, self.paper_day_value, self.paper_day_sub = self._card(cards, "Today's P/L", fmt_eur(self.account.today_pnl()), "Realized + unrealized · local day")
        self.paper_day_card.pack(side="left", fill="x", expand=True, padx=4)
        self.paper_equity_card, self.paper_equity_value, self.paper_equity_sub = self._card(cards, "Current equity", fmt_eur(self.account.initial), "Cash + virtual position value")
        self.paper_equity_card.pack(side="left", fill="x", expand=True, padx=(8,0))
        controls = tk.Frame(page, bg=BG); controls.pack(fill="x", pady=12)
        self._button(controls, "▶  Start / Resume bot", self.toggle_bot, primary=True).pack(side="left", padx=(0,8))
        self._button(controls, "■  Pause bot", self.pause_bot).pack(side="left", padx=4)
        self._button(controls, "Close virtual position", self.manual_close).pack(side="left", padx=4)
        self._button(controls, "Reset simulator", self.reset_simulator).pack(side="right")
        split = tk.Frame(page, bg=BG); split.pack(fill="both", expand=True)
        left = tk.Frame(split, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); left.pack(side="left", fill="both", expand=True, padx=(0,10))
        tk.Label(left, text="OPEN POSITION", bg=PANEL, fg=TEXT, font=("TkDefaultFont", 9, "bold")).pack(anchor="w", padx=14, pady=(12,7))
        self.position_detail = tk.Label(left, text="No open position. Bot waits for the full trend + momentum setup.", bg=PANEL, fg=MUTED, justify="left", anchor="nw", font=("TkDefaultFont", 9)); self.position_detail.pack(fill="both", expand=True, padx=14, pady=(0,12))
        right = tk.Frame(split, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); right.pack(side="right", fill="both", expand=True)
        tk.Label(right, text="RECENT PAPER TRADES", bg=PANEL, fg=TEXT, font=("TkDefaultFont", 9, "bold")).pack(anchor="w", padx=14, pady=(12,7))
        self.trades_tree = ttk.Treeview(right, columns=("time", "asset", "entry", "exit", "pnl", "reason"), show="headings", height=10)
        for col, title, width in [("time","Time",75),("asset","Asset",65),("entry","Entry",85),("exit","Exit",85),("pnl","Net P/L",85),("reason","Exit reason",145)]:
            self.trades_tree.heading(col, text=title); self.trades_tree.column(col, width=width, anchor="w")
        self.trades_tree.pack(fill="both", expand=True, padx=10, pady=(0,10))

    def _build_backtest_page(self) -> None:
        page = tk.Frame(self.content, bg=BG); self.pages["Backtest Lab"] = page
        tk.Label(page, text="TEST THE RULES ON REAL HISTORICAL CANDLES", bg=BG, fg=TEXT, font=("TkDefaultFont", 13, "bold")).pack(anchor="w", pady=(0,5))
        tk.Label(page, text="A backtest is historical simulation, not a forecast. Costs and slippage are deducted; results are not guaranteed to repeat.", bg=BG, fg=MUTED, font=("TkDefaultFont", 9)).pack(anchor="w", pady=(0,14))
        controls = tk.Frame(page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); controls.pack(fill="x", pady=(0,12))
        tk.Label(controls, text="Data interval", bg=PANEL, fg=MUTED).pack(side="left", padx=(14,6), pady=12)
        self.backtest_asset = tk.StringVar(value="BTC")
        ttk.Label(controls, text="Asset", background=PANEL, foreground=MUTED).pack(side="left", padx=(14, 5), pady=12)
        asset_cb = ttk.Combobox(controls, textvariable=self.backtest_asset, values=list(CRYPTO_ASSETS), state="readonly", width=7); asset_cb.pack(side="left", pady=12)
        self.backtest_interval = tk.StringVar(value="1h")
        ttk.Label(controls, text="Interval", background=PANEL, foreground=MUTED).pack(side="left", padx=(14, 5), pady=12)
        cb = ttk.Combobox(controls, textvariable=self.backtest_interval, values=list(INTERVALS), state="readonly", width=6); cb.pack(side="left", pady=12)
        self._button(controls, "Run backtest on real candles", self.run_backtest, primary=True).pack(side="left", padx=12, pady=7)
        self.backtest_status = tk.Label(controls, text="No backtest run yet", bg=PANEL, fg=MUTED); self.backtest_status.pack(side="right", padx=14)
        stats = tk.Frame(page, bg=BG); stats.pack(fill="x")
        self.bt_cards = {}
        for title in ["Net return", "Max drawdown", "Closed trades", "Win rate", "Profit factor"]:
            f, v, s = self._card(stats, title, "—", "Awaiting backtest"); f.pack(side="left", fill="x", expand=True, padx=4); self.bt_cards[title] = (v,s)
        chart_panel = tk.Frame(page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); chart_panel.pack(fill="both", expand=True, pady=12)
        tk.Label(chart_panel, text="BACKTEST EQUITY CURVE", bg=PANEL, fg=MUTED, font=("TkDefaultFont", 8, "bold")).pack(anchor="w", padx=13, pady=(10,2))
        self.bt_chart = EquityChart(chart_panel, height=260); self.bt_chart.pack(fill="both", expand=True, padx=8, pady=8)
        self.bt_detail = tk.Label(page, text="The test uses the most recent historical candles available from Kraken's public OHLC endpoint (up to 720 per request).", bg=BG, fg=MUTED, justify="left", wraplength=850, font=("TkDefaultFont", 9)); self.bt_detail.pack(anchor="w")

    def _build_knowledge_page(self) -> None:
        page = tk.Frame(self.content, bg=BG); self.pages["Knowledge Base"] = page
        tk.Label(page, text="TRADING KNOWLEDGE & RISK LIBRARY", bg=BG, fg=TEXT, font=("TkDefaultFont", 13, "bold")).pack(anchor="w", pady=(0,4))
        tk.Label(page, text=f"{len(KNOWLEDGE)} curated learning notes · source links · built in and available offline · not an AI model trained on millions of pages", bg=BG, fg=MUTED, font=("TkDefaultFont", 9)).pack(anchor="w", pady=(0,12))
        body = tk.Frame(page, bg=BG); body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg=PANEL, width=305, highlightbackground=BORDER, highlightthickness=1); left.pack(side="left", fill="y", padx=(0,10)); left.pack_propagate(False)
        self.knowledge_search = tk.StringVar()
        search = tk.Entry(left, textvariable=self.knowledge_search, bg=PANEL2, fg=TEXT, insertbackground=TEXT, relief="flat")
        search.pack(fill="x", padx=10, pady=10); search.insert(0, "Search lessons…")
        search.bind("<KeyRelease>", lambda _e: self.populate_knowledge())
        self.knowledge_list = tk.Listbox(left, bg=PANEL, fg=TEXT, selectbackground="#1b4770", selectforeground="white", relief="flat", highlightthickness=0, font=("TkDefaultFont", 9))
        self.knowledge_list.pack(fill="both", expand=True, padx=8, pady=(0,8)); self.knowledge_list.bind("<<ListboxSelect>>", self.show_knowledge_item)
        right = tk.Frame(body, bg=PANEL, highlightbackground=BORDER, highlightthickness=1); right.pack(side="left", fill="both", expand=True)
        self.knowledge_title = tk.Label(right, text="Choose a learning note", bg=PANEL, fg=TEXT, font=("TkDefaultFont", 14, "bold"), wraplength=650, justify="left"); self.knowledge_title.pack(anchor="w", padx=18, pady=(18,10))
        self.knowledge_body = tk.Label(right, text="The library covers chart data, indicators, position sizing, stops, costs, backtesting, volatility, execution and operational risk.", bg=PANEL, fg=MUTED, justify="left", anchor="nw", wraplength=700, font=("TkDefaultFont", 10)); self.knowledge_body.pack(fill="x", padx=18, pady=(0,14))
        self.knowledge_risk = tk.Label(right, text="", bg="#1b1a17", fg="#e6c997", justify="left", anchor="w", wraplength=700, font=("TkDefaultFont", 9)); self.knowledge_risk.pack(fill="x", padx=18, pady=(0,12))
        self.knowledge_source = self._button(right, "Open source reference ↗", lambda: None); self.knowledge_source.pack(anchor="w", padx=18, pady=(0,18))
        self.knowledge_url = ""
        self.populate_knowledge()
        if KNOWLEDGE: self.show_knowledge(0)

    def _build_settings_page(self) -> None:
        page = tk.Frame(self.content, bg=BG)
        self.pages["Settings"] = page
        tk.Label(page, text="SETTINGS & APP CONTROL", bg=BG, fg=TEXT,
                 font=("TkDefaultFont", 14, "bold")).pack(anchor="w", pady=(2, 5))
        tk.Label(page, text="Configure automatic updates, simulator risk limits and local data.",
                 bg=BG, fg=MUTED, font=("TkDefaultFont", 9)).pack(anchor="w", pady=(0, 15))

        # Put updater first so the repository field is visible without hunting through the page.
        updater = tk.Frame(page, bg="#12243a", highlightbackground="#47739b", highlightthickness=1)
        updater.pack(fill="x", pady=(0, 14))
        head = tk.Frame(updater, bg="#12243a")
        head.pack(fill="x", padx=18, pady=(15, 5))
        tk.Label(head, text="↻  APPLICATION UPDATER", bg="#12243a", fg=CYAN,
                 font=("TkDefaultFont", 11, "bold")).pack(side="left")
        tk.Label(head, text=f"INSTALLED v{APP_VERSION}", bg="#12243a", fg="#92b9d8",
                 font=("TkDefaultFont", 8, "bold")).pack(side="right")
        tk.Label(updater,
                 text="Connect to your public GitHub repository. The app checks for releases at startup and every 6 hours. Update files are SHA-256 checked before installation; your virtual account data stays outside the app folder.",
                 bg="#12243a", fg=MUTED, wraplength=900, justify="left",
                 font=("TkDefaultFont", 9)).pack(anchor="w", fill="x", padx=18, pady=(0, 12))
        repo_row = tk.Frame(updater, bg="#12243a")
        repo_row.pack(fill="x", padx=18, pady=(0, 8))
        tk.Label(repo_row, text="GitHub repository", bg="#12243a", fg=TEXT,
                 font=("TkDefaultFont", 9, "bold")).pack(anchor="w", pady=(0, 5))
        repo_input_row = tk.Frame(repo_row, bg="#12243a")
        repo_input_row.pack(fill="x")
        self.update_repo_var = tk.StringVar(value=self.update_repo or DEFAULT_UPDATE_REPO)
        self.update_repo_entry = tk.Entry(repo_input_row, textvariable=self.update_repo_var,
                 bg="#091625", fg=TEXT, insertbackground=TEXT, relief="flat",
                 highlightthickness=1, highlightbackground="#315474", highlightcolor=CYAN,
                 font=("TkDefaultFont", 10))
        self.update_repo_entry.pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 10))
        self._button(repo_input_row, "Save + check updates", self.save_update_source_and_check,
                     primary=True).pack(side="left")
        self.update_status_label = tk.Label(updater,
            text=("Repository saved · automatic release checks enabled" if self.update_repo else "Enter owner/name to connect updates."),
            bg="#12243a", fg=GREEN if self.update_repo else MUTED,
            font=("TkDefaultFont", 9, "bold"), anchor="w")
        self.update_status_label.pack(fill="x", padx=18, pady=(3, 10))
        actions = tk.Frame(updater, bg="#12243a")
        actions.pack(anchor="w", padx=18, pady=(0, 15))
        self._button(actions, "Check again", self.check_updates, compact=True).pack(side="left", padx=(0, 8))
        self._button(actions, "Open GitHub releases ↗", self.open_update_releases, compact=True).pack(side="left")

        risk_panel = tk.Frame(page, bg=PANEL, highlightbackground=GLASS_HIGHLIGHT, highlightthickness=1)
        risk_panel.pack(fill="x", pady=(0, 14))
        tk.Label(risk_panel, text="PAPER-TRADING RISK CONTROLS", bg=PANEL, fg=CYAN,
                 font=("TkDefaultFont", 10, "bold")).pack(anchor="w", padx=18, pady=(15, 7))
        tk.Label(risk_panel, text="Aggressive PAPER profile: bigger simulated positions and more entries. These are virtual-only limits, not a promise of profit.",
                 bg=PANEL, fg=MUTED, wraplength=900, justify="left",
                 font=("TkDefaultFont", 9)).pack(anchor="w", padx=18, pady=(0, 8))
        self.setting_vars: dict[str, tk.StringVar] = {}
        fields = [
            ("max_risk_pct", "Planned equity risk per trade (%)"),
            ("max_position_pct", "Maximum position value (% of equity)"),
            ("daily_loss_pct", "Daily equity-loss pause limit (%)"),
            ("fee_pct", "Simulated fee per side (%)"),
            ("slippage_pct", "Simulated slippage per side (%)"),
            ("max_spread_pct", "Maximum spread allowed for new entries (%)"),
            ("max_trades_per_day", "Maximum completed/open trades per day"),
        ]
        for key, label in fields:
            row = tk.Frame(risk_panel, bg=PANEL)
            row.pack(fill="x", padx=18, pady=7)
            tk.Label(row, text=label, bg=PANEL, fg=TEXT, width=43, anchor="w",
                     font=("TkDefaultFont", 9)).pack(side="left")
            var = tk.StringVar(value=str(getattr(self.account, key)))
            self.setting_vars[key] = var
            ent = tk.Entry(row, textvariable=var, bg=PANEL2, fg=TEXT, insertbackground=TEXT,
                           relief="flat", width=13, highlightthickness=1,
                           highlightbackground=BORDER, highlightcolor=CYAN)
            ent.pack(side="left", padx=10, ipady=6)
        self._button(risk_panel, "Save simulator settings", self.save_settings,
                     primary=True).pack(anchor="w", padx=18, pady=(10, 16))

        info = tk.Frame(page, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        info.pack(fill="x", pady=(0, 14))
        tk.Label(info, text="DATA, PRIVACY & SAFETY", bg=PANEL, fg=CYAN,
                 font=("TkDefaultFont", 10, "bold")).pack(anchor="w", padx=18, pady=(15, 7))
        safety = (
            "• Market data: public Kraken Spot REST endpoints; no exchange API key or account.\n"
            "• Scans active Kraken EUR spot pairs: BTC, ETH, SOL, XRP, ADA and DOGE. One open paper position at a time.\n"
            "• Your virtual balance and trades stay locally in ~/.local/share/kingseal-btc-paperlab/.\n"
            "• The bot always restarts paused and pauses on invalid or unavailable market data.\n"
            "• 1-minute strategy scans six coins, ranks valid setups, and enters only the strongest available signal.\n"
            "• This is a deterministic rule engine, not a trained language model or a guarantee of profit."
        )
        tk.Label(info, text=safety, bg=PANEL, fg=MUTED, justify="left", anchor="w",
                 font=("TkDefaultFont", 9)).pack(fill="x", padx=18, pady=(0, 15))
        self._button(page, "Open Kraken API documentation ↗",
                     lambda: webbrowser.open("https://docs.kraken.com/api/")).pack(anchor="w", pady=(0, 18))

    def open_update_releases(self) -> None:
        repo = self.update_repo_var.get().strip() if hasattr(self, "update_repo_var") else self.update_repo
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            repo = DEFAULT_UPDATE_REPO
        webbrowser.open(f"https://github.com/{repo}/releases")

    def show_page(self, name: str) -> None:
        self.current_page = name
        for page in self.pages.values():
            page.pack_forget()
        self.pages[name].pack(fill="both", expand=True, padx=2, pady=2)
        self.page_title.config(text=name)
        for nav_name, button in self.nav_buttons.items():
            active = nav_name == name
            button.configure(bg="#2a3749" if active else "#191b22",
                             fg=CYAN if active else MUTED,
                             highlightbackground="#3e759f" if active else "#172b40")
        self.content_canvas.yview_moveto(0.0)
        self.after_idle(self._sync_scroll_region)
        self.refresh_header()
        if name == "Paper Trader":
            self.update_paper_page()

    def refresh_header(self) -> None:
        if self.feed_status == "LIVE":
            self.header_status.config(text="● LIVE MARKET DATA", fg=GREEN)
        elif self.feed_status == "ERROR":
            self.header_status.config(text="● DATA ERROR", fg=RED)
        else:
            self.header_status.config(text="● CONNECTING", fg=AMBER)
        self.bot_btn.config(text="Ⅱ  Pause paper bot" if self.account.bot_running else "▶  Start paper bot", bg="#153d36" if self.account.bot_running else "#16436c")

    def change_interval(self, _event: Any = None) -> None:
        val = self.interval_var.get()
        if val in INTERVALS:
            if val != "1m":
                return
            self.interval_name = "1m"
            self.refresh_market()

    def periodic_refresh(self) -> None:
        self.refresh_market()
        self.after(POLL_SECONDS * 1000, self.periodic_refresh)

    def refresh_market(self) -> None:
        if self.fetching:
            return
        self.fetching = True
        def worker() -> None:
            try:
                markets = fetch_multi_market(1)
                self.after(0, lambda data=markets: self.market_success_multi(data))
            except Exception as exc:
                msg = str(exc)
                self.after(0, lambda m=msg: self.market_failure(m))
        threading.Thread(target=worker, daemon=True).start()

    def market_success_multi(self, markets: dict[str, dict[str, Any]]) -> None:
        self.fetching = False
        self.market_data = markets
        self.current_prices = {}
        diagnostics: list[dict[str, Any]] = []
        for symbol, data in markets.items():
            try:
                ticker = data["ticker"]
                price, bid, ask = (float(ticker[key][0]) for key in ("c", "b", "a"))
                if not all(finite_positive(value) for value in (price, bid, ask)) or bid > ask:
                    continue
                spread_pct = (ask - bid) / price * 100.0
                if spread_pct > 2.0 or len(data.get("candles", [])) < 101:
                    continue
                data["candles"] = normalize_candle_gaps(data["candles"], 60)
                data["ind"] = calculate_indicators(data["candles"])
                self.current_prices[symbol] = price
                setup, reason = entry_setup_at(data["candles"], data["ind"], len(data["candles"]) - 1)
                match = re.search(r"score (\d+)/7", reason, re.IGNORECASE)
                diagnostics.append({
                    "symbol": symbol, "setup": setup,
                    "score": int(match.group(1)) if match else 0,
                    "adx": float(data["ind"]["adx14"][-1]),
                    "reason": reason, "spread": spread_pct,
                })
            except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
                continue
        self.market_data = {key: value for key, value in self.market_data.items() if key in self.current_prices}
        self.scan_diagnostics = [item for item in diagnostics if item["symbol"] in self.market_data]
        if not self.market_data:
            self.market_failure("Kraken returned no valid EUR market with a complete 1-minute candle history. Check the connection and market feed.")
            return

        self.last_update = time.time()
        self.feed_status = "LIVE"
        self.feed_error = ""
        trade_message = None
        if self.account.position:
            held_symbol = str(self.account.position.get("asset_symbol", "BTC"))
            held = self.market_data.get(held_symbol)
            if held:
                ticker = held["ticker"]
                price, bid, ask = (float(ticker[key][0]) for key in ("c", "b", "a"))
                spread = (ask - bid) / price * 100.0
                trade_message = self.account.evaluate(
                    price, held["candles"][-1], held["ind"], held["candles"],
                    bid=bid, ask=ask, spread_pct=spread, asset_symbol=held_symbol,
                    asset_name=held["name"])
            else:
                self.account.bot_running = False
                self.account.save()
                trade_message = f"Bot paused: {held_symbol}/EUR data is temporarily unavailable. The virtual position is preserved; entries are blocked until the feed returns."
        elif self.account.bot_running:
            if self.account.daily_limit_hit():
                self.account.bot_running = False
                self.account.save()
                trade_message = "Daily equity-loss circuit breaker reached. Paper bot paused automatically."
            elif self.account.trades_today() >= self.account.max_trades_per_day:
                self.account.bot_running = False
                self.account.save()
                trade_message = f"Daily trade limit ({self.account.max_trades_per_day}) reached. Paper bot paused automatically."
            elif self.account.consecutive_losses >= self.account.max_consecutive_losses:
                self.account.bot_running = False
                self.account.save()
                trade_message = "Consecutive-loss circuit breaker reached. Paper bot paused automatically."
            candidates = sorted(
                (item for item in self.scan_diagnostics if item["setup"]),
                key=lambda item: (item["score"], item["adx"]), reverse=True)
            for candidate in candidates if self.account.bot_running else []:
                symbol = candidate["symbol"]
                data = self.market_data[symbol]
                ticker = data["ticker"]
                price, bid, ask = (float(ticker[key][0]) for key in ("c", "b", "a"))
                spread = (ask - bid) / price * 100.0
                trade_message = self.account.evaluate(
                    price, data["candles"][-1], data["ind"], data["candles"],
                    bid=bid, ask=ask, spread_pct=spread, asset_symbol=symbol,
                    asset_name=data["name"])
                if self.account.position or (trade_message and "Bot paused" in trade_message):
                    break
                # If an eligible setup is rejected only by execution/risk gates,
                # continue checking the next ranked market instead of going idle.

        if self.selected_asset not in self.market_data:
            self.selected_asset = "BTC" if "BTC" in self.market_data else next(iter(self.market_data))
        selected = self.market_data[self.selected_asset]
        self.ticker, self.candles, self.ind = selected["ticker"], selected["candles"], selected["ind"]
        price = float(self.ticker["c"][0])
        bid, ask = float(self.ticker["b"][0]), float(self.ticker["a"][0])
        self.update_market_ui(price, bid, ask)
        self.refresh_crypto_watchlist()

        ready_count = sum(1 for item in self.scan_diagnostics if item["setup"])
        best = max(self.scan_diagnostics, key=lambda item: (item["score"], item["adx"]), default=None)
        if trade_message:
            self.activity_text.config(text=f"{datetime.now().astimezone().strftime('%H:%M:%S')} · {trade_message}")
        elif self.account.position:
            held_symbol = str(self.account.position.get("asset_symbol", "BTC"))
            self.activity_text.config(text=f"RUNNING · scanning {len(self.market_data)} EUR markets · holding {held_symbol}; its stop/target is monitored on every refresh.")
        elif best:
            state = "RUNNING" if self.account.bot_running else "PAUSED"
            self.activity_text.config(text=(
                f"{state} · scanned {len(self.market_data)} coins · {ready_count} entry-ready · "
                f"best watch: {best['symbol']} ({best['score']}/7) · {best['reason']}"))
        else:
            self.activity_text.config(text=f"Scanning {len(self.market_data)} EUR markets · no complete setup on the latest closed 1-minute candles.")
        if hasattr(self, "scanner_status"):
            self.scanner_status.config(text=f"{len(self.market_data)} live markets · {ready_count} entry-ready · refreshed every {POLL_SECONDS}s")
        self.refresh_header()
        self.update_paper_page()


    def refresh_crypto_watchlist(self) -> None:
        if not hasattr(self, "watchlist_tree"):
            return
        for symbol, data in self.market_data.items():
            ticker = data["ticker"]
            price = float(ticker["c"][0])
            opening = float(ticker.get("o", price) or price)
            change = (price / opening - 1.0) * 100.0 if opening else 0.0
            signal, reason, _ = strategy_signal(data["candles"], data["ind"])
            score_match = re.search(r"(?:Entry )?score (\d+/7)", reason, re.IGNORECASE)
            score = score_match.group(1) if score_match else "—"
            held = "OPEN" if self.account.position and self.account.position.get("asset_symbol") == symbol else "—"
            values = (f"{symbol} / EUR", f"€{format_market_price(price)}", fmt_pct(change), signal, score, held)
            if self.watchlist_tree.exists(symbol):
                self.watchlist_tree.item(symbol, values=values)
            else:
                self.watchlist_tree.insert("", "end", iid=symbol, values=values)
        for symbol in self.watchlist_tree.get_children():
            if symbol not in self.market_data:
                self.watchlist_tree.delete(symbol)
        ready = sum(1 for item in getattr(self, "scan_diagnostics", []) if item.get("setup"))
        self.scanner_status.config(text=f"{len(self.market_data)} active markets · {ready} entry-ready · 1-minute data")

    def select_watchlist_asset(self, _event: Any = None) -> None:
        selected = self.watchlist_tree.selection() if hasattr(self, "watchlist_tree") else ()
        if not selected:
            return
        symbol = selected[0]
        if symbol not in self.market_data:
            return
        self.selected_asset = symbol
        data = self.market_data[symbol]
        if hasattr(self, "chart_title"):
            self.chart_title.config(text=f"LIVE {symbol}/EUR · 1-MINUTE CANDLES")
        self.ticker, self.candles, self.ind = data["ticker"], data["candles"], data["ind"]
        price, bid, ask = (float(self.ticker[k][0]) for k in ("c", "b", "a"))
        self.update_market_ui(price, bid, ask)
        self.update_paper_page()


    def market_failure(self, error: str) -> None:
        self.fetching = False; self.feed_status = "ERROR"; self.feed_error = error
        # Do not silently resume after an exchange/network outage. The user must restart it.
        if self.account.bot_running:
            self.account.bot_running = False
            self.account.save()
            self.activity_text.config(text="Paper bot paused automatically because market data failed validation or became unavailable. Resume manually after the live feed is healthy.")
        self.refresh_header(); self.risk_text.config(text=f"Market feed unavailable: {error}\nNew entries are blocked. The bot was paused and must be resumed manually.")
        self.price_sub.config(text="Last quote may be stale · do not treat as live")

    def update_market_ui(self, price: float, bid: float, ask: float) -> None:
        change = 0.0
        try:
            opening = float(self.ticker["o"]); change = (price / opening - 1) * 100 if opening else 0
        except Exception: pass
        self.price_value.config(text=f"€{format_market_price(price)}"); self.price_sub.config(text=f"Bid €{format_market_price(bid)}  ·  Ask €{format_market_price(ask)}  ·  Updated {datetime.now().astimezone().strftime('%H:%M:%S')}")
        self.change_value.config(text=fmt_pct(change), fg=GREEN if change >= 0 else RED)
        self.change_sub.config(text="Kraken ticker · rolling 24h open")
        held_price = self.current_prices.get(self.account.position.get("asset_symbol", "BTC"), self.account.position.get("last_price", price)) if self.account.position else price
        equity = self.account.equity(held_price); pnl = equity - self.account.initial
        self.equity_value.config(text=fmt_eur(equity)); self.equity_sub.config(text=f"Virtual cash {fmt_eur(self.account.cash)}")
        self.pnl_value.config(text=fmt_eur(pnl), fg=GREEN if pnl >= 0 else RED); self.pnl_sub.config(text=f"{fmt_pct(pnl/self.account.initial*100 if self.account.initial else 0)} vs starting balance")
        sig, why, strength = strategy_signal(self.candles, self.ind)
        self.chart_title.config(text=f"LIVE {self.selected_asset}/EUR · 1-MINUTE CANDLES")
        self.signal_value.config(text=sig, fg=GREEN if sig == "BUY SETUP" else RED if sig == "DEFENSIVE" else AMBER)
        self.signal_reason.config(text=why)
        i = len(self.candles)-1
        indicator_rows = [
            ("EMA 12", self.ind["ema12"][i]), ("EMA 26", self.ind["ema26"][i]),
            ("EMA 50", self.ind["ema50"][i]), ("RSI 14", strength),
            ("ATR 14", self.ind["atr14"][i]), ("ATR %", self.ind["atr14"][i] / price * 100 if price else 0),
            ("ADX 14", self.ind["adx14"][i]), ("MACD hist", self.ind["macd_hist"][i]),
        ]
        for key, val in indicator_rows:
            formatted = f"{val:.1f}%" if key == "ATR %" else f"{val:.2f}"
            self.metric_labels[key].config(text=formatted)
        risk_lines = []
        atr_pct = self.ind["atr14"][i] / price * 100 if price else 0
        if atr_pct > 3: risk_lines.append(f"High short-term volatility: ATR is {atr_pct:.2f}% of price.")
        if self.ind["adx14"][i] < 18: risk_lines.append(f"Trend strength is weak: ADX {self.ind['adx14'][i]:.1f} (entry threshold 18).")
        if self.ind["macd_hist"][i] <= 0: risk_lines.append("MACD histogram is not positive: bullish momentum confirmation is absent.")
        if self.account.daily_limit_hit(held_price): risk_lines.append("Daily mark-to-market equity-loss limit reached: entries disabled.")
        if self.account.trades_today() >= self.account.max_trades_per_day: risk_lines.append("Daily trade-count cap reached.")
        if self.account.consecutive_losses >= self.account.max_consecutive_losses: risk_lines.append("Consecutive-loss circuit breaker active.")
        spread_pct = ((ask - bid) / price * 100.0) if self.ticker and price else 0.0
        if self.ticker and spread_pct > self.account.max_spread_pct: risk_lines.append(f"Wide spread: {spread_pct:.3f}% exceeds entry limit.")
        if self.account.position: risk_lines.append(f"Open {self.account.position.get('asset_symbol', 'BTC')} paper position · stop {fmt_eur(self.account.position['stop'])} · target {fmt_eur(self.account.position['take'])}.")
        if not risk_lines: risk_lines.append("No risk rule currently triggered. This does not mean the market is safe.")
        self.risk_text.config(text="\n".join(risk_lines))
        held_position = self.account.position if self.account.position and self.account.position.get("asset_symbol", "BTC") == self.selected_asset else None
        self.chart.set_data(self.candles, self.ind, held_position, self.selected_asset)

    def toggle_bot(self) -> None:
        if self.feed_status != "LIVE" or not self.market_data:
            messagebox.showwarning("Market data not ready", "Wait until the Kraken crypto scanner has loaded before starting the paper bot."); return
        if self.account.bot_running:
            self.pause_bot(); return
        held_bid = self.account.position.get("last_price") if self.account.position else None
        if self.account.daily_limit_hit(held_bid):
            messagebox.showwarning("Daily limit reached", "The daily mark-to-market equity-loss limit has been reached. The bot is paused until the next local day."); return
        if self.account.consecutive_losses >= self.account.max_consecutive_losses:
            messagebox.showwarning("Risk circuit breaker", "The consecutive-loss circuit breaker is active. The bot is paused until the next local day."); return
        self.account.bot_running = True
        self.account.save()
        self.activity_text.config(text="Aggressive paper scanner started. Refreshing all active EUR markets and ranking their 1-minute setups…")
        self.refresh_header()
        self.refresh_market()


    def pause_bot(self) -> None:
        self.account.bot_running = False; self.account.save(); self.activity_text.config(text="Paper bot paused. Any open virtual position remains visible; virtual protective levels continue to be monitored while the app is open."); self.refresh_header()

    def manual_close(self) -> None:
        if not self.account.position:
            messagebox.showinfo("No open position", "There is no open virtual crypto position."); return
        symbol = str(self.account.position.get("asset_symbol", "BTC"))
        held_data = self.market_data.get(symbol)
        if not held_data:
            messagebox.showwarning("No live price", f"Cannot simulate a close: no current {symbol}/EUR quote is available."); return
        msg = self.account.close_position(float(held_data["ticker"]["b"][0]), "Manual paper close", self.account.last_processed_candles.get(symbol, self.account.last_processed_candle))
        self.activity_text.config(text=msg); self.update_paper_page(); self.update_dashboard_paper_values()

    def reset_simulator(self) -> None:
        if not messagebox.askyesno("Reset paper account", "Reset virtual balance, open position and trade history to €1,000? This cannot be undone."):
            return
        self.account = PaperAccount()
        self.account.initial = STARTING_BALANCE; self.account.cash = STARTING_BALANCE
        self.account.position = None; self.account.trades = []; self.account.bot_running = False
        self.account.last_processed_candle = 0; self.account.last_exit_candle = 0
        self.account.consecutive_losses = 0
        self.account.daily_start_date = datetime.now().astimezone().date().isoformat()
        self.account.daily_start_equity = STARTING_BALANCE
        self.account.save()
        self.activity_text.config(text="Paper account reset to €1,000 virtual cash. Bot is paused.")
        self.update_paper_page(); self.refresh_header()
        if self.ticker: self.update_market_ui(float(self.ticker["c"][0]), float(self.ticker["b"][0]), float(self.ticker["a"][0]))

    def update_dashboard_paper_values(self) -> None:
        if self.ticker:
            p = float(self.ticker["c"][0]); eq = self.account.equity(p); pnl = eq-self.account.initial
            self.equity_value.config(text=fmt_eur(eq)); self.equity_sub.config(text=f"Virtual cash {fmt_eur(self.account.cash)}")
            self.pnl_value.config(text=fmt_eur(pnl), fg=GREEN if pnl >= 0 else RED)
            self.pnl_sub.config(text=f"{fmt_pct(pnl/self.account.initial*100 if self.account.initial else 0)} vs starting balance")

    def update_paper_page(self) -> None:
        if not hasattr(self, "paper_cash_value"): return
        self.paper_cash_value.config(text=fmt_eur(self.account.cash))
        price = float(self.ticker["c"][0]) if self.ticker else 0.0
        held_symbol = str(self.account.position.get("asset_symbol", "BTC")) if self.account.position else self.selected_asset
        held_price = self.current_prices.get(held_symbol, price)
        equity = self.account.equity(held_price)
        self.paper_equity_value.config(text=fmt_eur(equity))
        day_pnl = self.account.today_pnl(held_price if held_price > 0 else None)
        self.paper_day_value.config(text=fmt_eur(day_pnl), fg=GREEN if day_pnl >= 0 else RED)
        if self.account.position:
            p = self.account.position
            asset_symbol = p.get("asset_symbol", "BTC")
            self.paper_position_value.config(text=f"{asset_symbol} · {p['qty']:.6f}")
            self.paper_position_sub.config(text=f"Entry €{format_market_price(float(p['entry']))}")
            current_val = p["qty"]*held_price
            floating = current_val - p["qty"]*p["entry"] - p["entry_fee"]
            self.position_detail.config(text=(f"Asset: {asset_symbol}/EUR\nQuantity: {p['qty']:.6f} {asset_symbol}\nEntry: €{format_market_price(float(p['entry']))}\nCurrent price: €{format_market_price(float(held_price))}\n"
                f"Unrealized P/L (approx.): {fmt_eur(floating)}\nProtective stop: €{format_market_price(float(p['stop']))}\nTarget: €{format_market_price(float(p['take']))}\n"
                f"Opened: {p['opened']}\nEntry reason: {p['reason']}\nSpread at entry: {p.get('spread_pct_at_entry', 0):.3f}%\n"
                f"Re-entry cooldown: {self.account.cooldown_candles} closed candles\n\nThis position is virtual. It is not held on an exchange."))
        else:
            self.paper_position_value.config(text="None"); self.paper_position_sub.config(text="Waiting for a valid setup")
            self.position_detail.config(text=(f"No open virtual position. The bot scans active EUR spot markets for BTC, ETH, SOL, XRP, ADA and DOGE.\n"
                f"Guardrails: {self.account.cooldown_candles}-candle cooldown · max {self.account.max_trades_per_day} trades/day · pause after {self.account.max_consecutive_losses} consecutive losses · {self.account.daily_loss_pct:.2f}% daily equity-loss limit.\n"
                "Aggressive paper profile · one open coin at a time · no leverage · no real orders."))
        for item in self.trades_tree.get_children(): self.trades_tree.delete(item)
        for t in reversed(self.account.trades[-50:]):
            dt = str(t.get("time", ""))[11:19]
            color_tag = "positive" if float(t.get("pnl",0)) >= 0 else "negative"
            self.trades_tree.insert("", "end", values=(dt, t.get("asset_symbol", "BTC"), f"€{format_market_price(float(t.get('entry',0)))}", f"€{format_market_price(float(t.get('exit',0)))}", fmt_eur(float(t.get("pnl",0))), t.get("reason", "")), tags=(color_tag,))
        self.trades_tree.tag_configure("positive", foreground=GREEN); self.trades_tree.tag_configure("negative", foreground=RED)

    def save_settings(self) -> None:
        try:
            vals = {k: float(v.get().replace(",", ".")) for k,v in self.setting_vars.items()}
            bounds = {"max_risk_pct": (0.10, 1.00), "max_position_pct": (5.0, 30.0), "daily_loss_pct": (0.5, 4.0), "fee_pct": (0.0, 2.0), "slippage_pct": (0.0, 2.0), "max_spread_pct": (0.01, 0.25), "max_trades_per_day": (1.0, 12.0)}
            for k, x in vals.items():
                lo, hi = bounds[k]
                if not lo <= x <= hi: raise ValueError(f"{k}: enter a value from {lo} to {hi}.")
                setattr(self.account, k, int(x) if k == "max_trades_per_day" else x)
            self.account.save(); messagebox.showinfo("Settings saved", "Paper simulator settings saved. These values only affect virtual trading.")
        except ValueError as exc:
            messagebox.showerror("Invalid setting", str(exc))

    def save_update_source_and_check(self) -> None:
        repo = self.update_repo_var.get().strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            messagebox.showerror("Invalid update source", "Enter a public GitHub repository in owner/name format, for example yourname/KingSealBTC-PaperLab.")
            return
        self.update_repo = repo
        self.app_config["update_repo"] = repo
        try:
            save_app_config(self.app_config)
        except OSError as exc:
            messagebox.showerror("Could not save update source", str(exc)); return
        self.check_updates()

    def check_updates_silent(self) -> None:
        if self.update_repo:
            self.check_updates(silent=True)

    def periodic_update_check(self) -> None:
        self.check_updates_silent()
        self.after(6 * 60 * 60 * 1000, self.periodic_update_check)

    def check_updates(self, silent: bool = False) -> None:
        if self.update_checking:
            return
        repo = self.update_repo
        if hasattr(self, "update_repo_var"):
            repo = self.update_repo_var.get().strip() or repo
        if not repo:
            if hasattr(self, "update_status_label"):
                self.update_status_label.config(text="Update source not configured. Add your public GitHub owner/name first.")
            if not silent:
                messagebox.showinfo("Updater not configured", "The app includes an updater, but it needs a public GitHub repository that hosts its releases. Configure owner/name in Settings first.")
            return
        self.update_checking = True
        if hasattr(self, "update_status_label"):
            self.update_status_label.config(text="Checking the latest public GitHub release…")

        def worker() -> None:
            try:
                from updater import fetch_latest_release, is_newer_version
                release = fetch_latest_release(repo)
                newer = is_newer_version(release["version"], APP_VERSION)
                self.after(0, lambda r=release, n=newer, source=repo: self._update_check_complete(r, n, silent, source))
            except Exception as exc:
                self.after(0, lambda e=str(exc): self._update_check_failed(e, silent))
        threading.Thread(target=worker, daemon=True).start()

    def _update_check_complete(self, release: dict[str, Any], newer: bool, silent: bool, repo: str = "") -> None:
        self.update_checking = False
        self.latest_release = release if newer else None
        self.latest_release_repo = repo or self.update_repo
        if newer:
            ver = release["version"]
            self.update_banner_label.config(text=f"THIS APP IS AN OLDER VERSION. PLEASE UPDATE. · v{ver} AVAILABLE")
            self.update_banner_button.config(text=f"Update to v{ver}")
            self.update_banner.pack(fill="x", padx=24, pady=(0,7), before=self.content_view)
            status = f"Update available: v{ver}. The downloaded archive's SHA-256 digest will be verified before installation."
            if not silent:
                messagebox.showinfo("Update available", f"KingSeal BTC PaperLab v{ver} is available. The bot will be paused before updating.")
        else:
            self.update_banner.pack_forget()
            status = f"You are up to date (v{APP_VERSION}). Latest release: {release['version']}."
            if not silent:
                messagebox.showinfo("No update available", status)
        if hasattr(self, "update_status_label"):
            self.update_status_label.config(text=status)

    def _update_check_failed(self, error: str, silent: bool) -> None:
        self.update_checking = False
        if hasattr(self, "update_status_label"):
            self.update_status_label.config(text=f"Update check failed: {error}")
        if not silent:
            messagebox.showerror("Update check failed", error)

    def install_update(self) -> None:
        if not self.latest_release:
            messagebox.showwarning("No update", "Check for an update first."); return
        if self.account.bot_running:
            self.account.bot_running = False
            self.account.save()
        release = self.latest_release
        ok = messagebox.askyesno("Install update", f"Install KingSeal BTC PaperLab v{release['version']}?\n\nThe simulator will pause and close. Your virtual account and trade history are stored separately and will be preserved.")
        if not ok:
            return
        helper = Path(__file__).with_name("updater.py")
        if not helper.is_file():
            messagebox.showerror("Updater missing", "The update helper is missing. Reinstall the app from a complete package."); return
        try:
            subprocess.Popen([
                sys.executable, str(helper), "--apply", self.latest_release_repo or self.update_repo,
                str(release["version"]), str(release["download_url"]), str(release["digest"]),
                str(Path(__file__).resolve().parent), str(os.getpid()),
            ], cwd=str(Path(__file__).resolve().parent), start_new_session=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.account.bot_running = False
            self.account.save()
            self.destroy()
        except OSError as exc:
            messagebox.showerror("Could not start updater", str(exc))

    def populate_knowledge(self) -> None:
        if not hasattr(self, "knowledge_list"): return
        q = self.knowledge_search.get().strip().lower()
        if q == "search lessons…": q = ""
        self.filtered_knowledge = [i for i, k in enumerate(KNOWLEDGE) if q in (k["title"]+k["category"]+k["body"]+k["risk"]).lower()]
        self.knowledge_list.delete(0, "end")
        for i in self.filtered_knowledge: self.knowledge_list.insert("end", f"{KNOWLEDGE[i]['category']}  ·  {KNOWLEDGE[i]['title']}")

    def show_knowledge_item(self, _event: Any = None) -> None:
        sel = self.knowledge_list.curselection()
        if sel: self.show_knowledge(self.filtered_knowledge[sel[0]])

    def show_knowledge(self, idx: int) -> None:
        item = KNOWLEDGE[idx]
        self.knowledge_title.config(text=item["title"])
        self.knowledge_body.config(text=item["body"])
        self.knowledge_risk.config(text="RISK NOTE  ·  " + item["risk"])
        self.knowledge_url = item["url"]
        self.knowledge_source.config(command=lambda u=item["url"]: webbrowser.open(u))

    def run_backtest(self) -> None:
        interval_name = self.backtest_interval.get()
        interval = INTERVALS.get(interval_name, 60)
        asset = self.backtest_asset.get() if hasattr(self, "backtest_asset") else "BTC"
        pair = CRYPTO_ASSETS.get(asset, CRYPTO_ASSETS["BTC"])["fallback_pair"]
        self.backtest_status.config(text=f"Loading {asset}/EUR historical data…")
        def worker() -> None:
            try:
                _ticker, candles = fetch_market(interval, pair=pair)
                result = self.backtest(candles)
                self.after(0, lambda: self.show_backtest(result, interval_name, len(candles)))
            except Exception as exc:
                self.after(0, lambda e=str(exc): self.backtest_status.config(text=f"Error: {e}"))
        threading.Thread(target=worker, daemon=True).start()

    def backtest(self, candles: list[dict[str, float]]) -> dict[str, Any]:
        """Chronological next-bar-open simulation with costs and conservative exits."""
        if len(candles) < 180:
            raise ValueError("At least 180 closed candles are required for a meaningful split backtest.")
        ind = calculate_indicators(candles)
        fee = self.account.fee_pct / 100.0
        slip = self.account.slippage_pct / 100.0
        # Kraken OHLC candles do not include historical bid/ask, so assume the configured
        # maximum allowed spread on every simulated round trip rather than silently using zero.
        half_spread = min(self.account.max_spread_pct, 0.15) / 200.0
        sell_cost_rate = slip + half_spread
        buy_cost_rate = slip + half_spread
        risk_pct = min(self.account.max_risk_pct, 1.00) / 100.0
        position_cap = min(self.account.max_position_pct, 30.0) / 100.0
        daily_loss_pct = min(self.account.daily_loss_pct, 4.0)
        split = max(120, int(len(candles) * 0.70))

        def simulate(first: int, last: int) -> dict[str, Any]:
            cash = STARTING_BALANCE
            pos: dict[str, float] | None = None
            trades: list[dict[str, Any]] = []
            curve = [cash]
            peak = cash
            max_dd = 0.0
            last_exit = -10_000
            active_day = datetime.fromtimestamp(candles[first]["time"]).astimezone().date()
            daily_start_equity = cash
            daily_trades = 0
            consecutive_losses = 0
            daily_blocked = False
            last_equity = cash

            def close_at(exit_price: float, reason: str) -> float:
                nonlocal cash, pos, consecutive_losses, last_exit
                assert pos is not None
                fill = max(0.0, exit_price * (1.0 - sell_cost_rate))
                gross = pos["qty"] * (fill - pos["entry"])
                exit_fee = pos["qty"] * fill * fee
                net = gross - exit_fee - pos["entry_fee"]
                cash += pos["qty"] * fill - exit_fee
                trades.append({"pnl": net, "reason": reason})
                if net < 0:
                    consecutive_losses += 1
                else:
                    consecutive_losses = 0
                pos = None
                return net

            for i in range(max(first, 101), last):
                c = candles[i]
                previous = i - 1
                bar_day = datetime.fromtimestamp(c["time"]).astimezone().date()
                if bar_day != active_day:
                    active_day = bar_day
                    # Use the prior bar's marked equity as the new day's opening baseline.
                    daily_start_equity = last_equity
                    daily_trades = 0
                    consecutive_losses = 0
                    daily_blocked = False

                threshold_equity = daily_start_equity * (1.0 - daily_loss_pct / 100.0)
                exited_this_bar = False

                if pos:
                    # Candidate downside exits. If a protective stop and daily circuit breaker
                    # both fall inside the candle, choose the lower (worse) exit price.
                    downside_exits: list[tuple[float, str]] = []
                    stop = float(pos["stop"])
                    if c["open"] <= stop:
                        downside_exits.append((c["open"], "Gap stop"))
                    elif c["low"] <= stop:
                        downside_exits.append((stop, "Protective stop"))

                    daily_price = (threshold_equity - cash) / pos["qty"] if pos["qty"] > 0 else -1.0
                    if daily_price > 0:
                        if c["open"] <= daily_price:
                            downside_exits.append((c["open"], "Daily equity-loss breaker"))
                        elif c["low"] <= daily_price:
                            downside_exits.append((daily_price, "Daily equity-loss breaker"))

                    if downside_exits:
                        exit_price, exit_reason = min(downside_exits, key=lambda x: x[0])
                        close_at(exit_price, exit_reason)
                        last_exit = i
                        exited_this_bar = True
                        if trades[-1]["reason"] == "Daily equity-loss breaker" or cash <= threshold_equity:
                            daily_blocked = True
                        if consecutive_losses >= 2:
                            daily_blocked = True
                    else:
                        take = float(pos["take"])
                        if c["open"] >= take:
                            close_at(c["open"], "Gap target")
                            last_exit = i
                            exited_this_bar = True
                        elif c["high"] >= take:
                            close_at(take, "Target")
                            last_exit = i
                            exited_this_bar = True
                        else:
                            prev_defensive = (
                                ind["ema12"][previous] < ind["ema26"][previous]
                                or candles[previous]["close"] < ind["ema50"][previous]
                            )
                            if prev_defensive:
                                close_at(c["open"], "Trend exit at next open")
                                last_exit = i
                                exited_this_bar = True
                            else:
                                pos["high"] = max(pos["high"], c["high"])
                                atr_now = ind["atr14"][i]
                                if finite_positive(atr_now):
                                    # This stop change is only active from the following candle.
                                    pos["stop"] = max(pos["stop"], pos["high"] - 2.5 * atr_now)

                if pos is None and not exited_this_bar:
                    if cash <= threshold_equity:
                        daily_blocked = True
                    if consecutive_losses >= 2:
                        daily_blocked = True
                    if not daily_blocked and daily_trades < self.account.max_trades_per_day and i - last_exit >= self.account.cooldown_candles:
                        setup, reason = entry_setup_at(candles, ind, previous)
                        atr_prev = ind["atr14"][previous]
                        if setup and finite_positive(atr_prev):
                            buy = c["open"] * (1.0 + buy_cost_rate)
                            stop_distance = max(1.5 * atr_prev, buy * 0.0025)
                            target_distance = max(6.0 * atr_prev, buy * 0.018)
                            round_trip_cost_distance = buy * (
                                2.0 * (self.account.fee_pct + self.account.slippage_pct)
                                + min(self.account.max_spread_pct, 0.15)
                            ) / 100.0
                            stop = buy - stop_distance
                            risk_cash = cash * risk_pct
                            risk_per_btc = stop_distance + stop * sell_cost_rate + (buy + stop) * fee
                            qty = min(
                                risk_cash / risk_per_btc,
                                cash * position_cap / buy,
                                cash / (buy * (1.0 + fee)),
                            ) if risk_per_btc > 0 else 0.0
                            net_reward_distance = target_distance - round_trip_cost_distance
                            net_risk_distance = stop_distance + round_trip_cost_distance
                            if (finite_positive(qty) and net_reward_distance > 0
                                    and net_reward_distance >= net_risk_distance * 1.05):
                                cost = qty * buy
                                entry_fee = cost * fee
                                cash -= cost + entry_fee
                                pos = {"qty": qty, "entry": buy, "entry_fee": entry_fee,
                                       "stop": stop, "take": buy + target_distance, "high": buy}
                                daily_trades += 1
                                # A new position may hit a stop/target in its entry candle.
                                # If both are touched, stop wins because OHLC has no path detail.
                                entry_exits: list[tuple[float, str]] = []
                                if c["open"] <= stop:
                                    entry_exits.append((c["open"], "Entry gap stop"))
                                elif c["low"] <= stop:
                                    entry_exits.append((stop, "Entry-bar stop"))
                                entry_daily_price = (threshold_equity - cash) / qty if qty > 0 else -1.0
                                if entry_daily_price > 0:
                                    if c["open"] <= entry_daily_price:
                                        entry_exits.append((c["open"], "Entry daily-loss breaker"))
                                    elif c["low"] <= entry_daily_price:
                                        entry_exits.append((entry_daily_price, "Entry daily-loss breaker"))
                                if entry_exits:
                                    exit_price, exit_reason = min(entry_exits, key=lambda x: x[0])
                                    close_at(exit_price, exit_reason)
                                    last_exit = i
                                    exited_this_bar = True
                                    if "daily-loss" in exit_reason or cash <= threshold_equity:
                                        daily_blocked = True
                                    if consecutive_losses >= 2:
                                        daily_blocked = True
                                elif c["open"] >= pos["take"]:
                                    close_at(c["open"], "Entry gap target")
                                    last_exit = i
                                    exited_this_bar = True
                                elif c["high"] >= pos["take"]:
                                    close_at(pos["take"], "Entry-bar target")
                                    last_exit = i
                                    exited_this_bar = True

                mark = c["close"]
                equity = cash + (pos["qty"] * mark if pos else 0.0)
                if equity <= threshold_equity:
                    # If the position is still open, the intrabar daily threshold should already
                    # have been caught by the candle low; this guard blocks later entries.
                    daily_blocked = True
                curve.append(equity)
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak * 100.0 if peak > 0 else 0.0)
                last_equity = equity

            if pos:
                final_price = candles[last - 1]["close"]
                close_at(final_price, "End of test window")
                last_exit = last - 1
                if curve:
                    curve[-1] = cash
                if peak > 0:
                    max_dd = max(max_dd, (peak - cash) / peak * 100.0)
            wins = [t for t in trades if t["pnl"] > 0]
            losses = [t for t in trades if t["pnl"] < 0]
            gross_profit = sum(t["pnl"] for t in wins)
            gross_loss = abs(sum(t["pnl"] for t in losses))
            return {
                "final": cash, "return_pct": (cash / STARTING_BALANCE - 1) * 100.0,
                "max_dd": max_dd, "trades": trades, "count": len(trades),
                "win_rate": len(wins) / len(trades) * 100 if trades else 0.0,
                "profit_factor": gross_profit / gross_loss if gross_loss else (float("inf") if gross_profit else 0.0),
                "curve": curve,
            }

        full = simulate(101, len(candles))
        oos = simulate(split, len(candles))
        full.update({"initial": STARTING_BALANCE, "first": candles[0]["time"], "last": candles[-1]["time"],
                     "out_sample_return": oos["return_pct"], "out_sample_count": oos["count"],
                     "out_sample_max_dd": oos["max_dd"], "split_index": split})
        return full

    def show_backtest(self, result: dict[str, Any], interval_name: str, count: int) -> None:
        self.backtest_result = result
        values = {"Net return": (fmt_pct(result["return_pct"]), f"Ending {fmt_eur(result['final'])}"),
                  "Max drawdown": (f"-{result['max_dd']:.2f}%", "Peak-to-trough decline"),
                  "Closed trades": (str(result["count"]), "Including end-of-sample close"),
                  "Win rate": (f"{result['win_rate']:.1f}%", "Winning trades / all closed trades"),
                  "Profit factor": ("∞" if math.isinf(result["profit_factor"]) else f"{result['profit_factor']:.2f}", "Gross wins / gross losses")}
        for k,(v,s) in values.items(): self.bt_cards[k][0].config(text=v, fg=GREEN if (k=="Net return" and result["return_pct"]>=0) else RED if k in ("Net return","Max drawdown") else TEXT); self.bt_cards[k][1].config(text=s)
        self.bt_chart.set_values(result["curve"])
        start = datetime.fromtimestamp(result["first"]).strftime("%d %b %Y")
        end = datetime.fromtimestamp(result["last"]).strftime("%d %b %Y")
        self.bt_detail.config(text=(f"Test window: {start} → {end} · {count} closed candles · {interval_name}. Full-window return {fmt_pct(result['return_pct'])}; chronological 30% holdout return {fmt_pct(result['out_sample_return'])} across {result['out_sample_count']} trades (holdout max drawdown {result['out_sample_max_dd']:.2f}%). "
            f"Starting virtual balance €1,000. Fees {self.account.fee_pct:.2f}% and slippage {self.account.slippage_pct:.2f}% per side; OHLC-only backtests also assume the maximum allowed spread because historical bid/ask quotes are unavailable. Signals use a closed candle and execute no earlier than the next candle open. Intrabar stop/target ambiguity assumes the worse outcome. Historical results are not predictions."))
        self.backtest_status.config(text="Backtest complete · historical only")


def main() -> None:
    try:
        app = App()
        app.mainloop()
    except tk.TclError as exc:
        raise SystemExit(f"Could not start Tkinter UI: {exc}\nInstall Tkinter with: sudo apt install python3-tk")


if __name__ == "__main__":
    main()
