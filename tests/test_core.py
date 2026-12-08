import hashlib
import json
import math
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import main
import updater


class PaperLabTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.data_dir = base / "data"
        self.data_dir.mkdir()
        self.state_file = self.data_dir / "state.json"
        self.config_file = self.data_dir / "config.json"
        self.patches = [
            patch.object(main, "DATA_DIR", self.data_dir),
            patch.object(main, "STATE_FILE", self.state_file),
            patch.object(main, "APP_CONFIG_FILE", self.config_file),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    @staticmethod
    def sample_candles(count=130, start=1_700_000_000):
        rows = []
        for i in range(count):
            close = 100.0 + i * 0.02 + math.sin(i / 4.0) * 0.15
            rows.append({
                "time": float(start + i * 60), "open": close - 0.04,
                "high": close + 0.25, "low": close - 0.25,
                "close": close, "volume": 10.0 + (i % 5),
            })
        return rows

    def test_new_account_is_paused_and_uses_tight_defaults(self):
        acct = main.PaperAccount()
        self.assertFalse(acct.bot_running)
        self.assertEqual(acct.cash, 1000.0)
        self.assertEqual(acct.max_risk_pct, 0.90)
        self.assertEqual(acct.max_position_pct, 25.0)
        self.assertEqual(acct.daily_loss_pct, 4.0)
        self.assertEqual(acct.max_trades_per_day, 8)
        self.assertEqual(main.DEFAULT_INTERVAL, 1)
        self.assertEqual(main.INTERVALS["1m"], 1)

    def test_adx_and_macd_indicators_are_finite_and_aligned(self):
        candles = self.sample_candles(260)
        indicators = main.calculate_indicators(candles)
        self.assertEqual(len(indicators["adx14"]), len(candles))
        self.assertEqual(len(indicators["macd_hist"]), len(candles))
        self.assertTrue(all(math.isfinite(x) for x in indicators["adx14"]))
        self.assertTrue(all(math.isfinite(x) for x in indicators["macd_hist"]))
        self.assertTrue(any(x > 0 for x in indicators["adx14"][40:]))

    def test_entry_rejected_when_spread_is_too_wide(self):
        acct = main.PaperAccount()
        message = acct.open_position(100.0, 1.0, "test", spread_pct=0.30)
        self.assertIn("spread", message.lower())
        self.assertIsNone(acct.position)
        self.assertEqual(acct.cash, 1000.0)

    def test_position_respects_small_notional_cap_and_records_net_costs(self):
        acct = main.PaperAccount()
        message = acct.open_position(100.0, 1.0, "test setup", spread_pct=0.05, candle_time=1000)
        self.assertIn("Paper BUY", message)
        pos = acct.position
        self.assertIsNotNone(pos)
        assert pos is not None
        self.assertLessEqual(pos["qty"] * pos["entry"], 1000.0 * 0.25 * 1.001)
        close = acct.close_position(95.0, "test exit", 1060)
        self.assertIn("net P/L", close)
        self.assertEqual(len(acct.trades), 1)
        trade = acct.trades[0]
        self.assertLess(trade["pnl"], 0)
        self.assertGreater(trade["total_fees"], 0)
        self.assertIsNone(acct.position)

    def test_unrealized_loss_is_in_daily_equity_loss(self):
        acct = main.PaperAccount()
        acct.position = {
            "qty": 2.0, "entry": 100.0, "stop": 1.0, "take": 200.0,
            "high": 100.0, "entry_fee": 0.1, "last_price": 100.0,
            "opened": main.now_iso(), "reason": "test",
        }
        acct.cash = 800.0
        acct.daily_start_equity = 1000.0
        self.assertTrue(acct.daily_limit_hit(70.0))

    def test_public_kraken_requests_are_rate_limited(self):
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b'{"error": [], "result": {"ok": true}}'

        original_last = main._KRAKEN_LAST_REQUEST_AT
        main._KRAKEN_LAST_REQUEST_AT = 0.0
        try:
            with patch.object(main.urllib.request, "urlopen", side_effect=[FakeResponse(), FakeResponse()]) as urlopen, \
                 patch.object(main.time, "monotonic", side_effect=[100.0, 100.0, 100.2, 101.26]), \
                 patch.object(main.time, "sleep") as sleep:
                main.request_json("Ticker")
                main.request_json("OHLC")
            self.assertEqual(urlopen.call_count, 2)
            sleep.assert_called_once()
            self.assertAlmostEqual(sleep.call_args.args[0], 0.85, places=2)
        finally:
            main._KRAKEN_LAST_REQUEST_AT = original_last

    def test_corrupted_or_malformed_quote_is_rejected(self):
        good_ticker = {"c": [100.0], "b": [99.9], "a": [100.1]}
        with patch.object(main, "request_json", side_effect=[{"x": good_ticker}, {"x": [[1000, 100, 101, 99, 100, 100, 2]] * 103 + [[999999, 100, 101, 99, 100, 100, 2]], "last": "x"}]):
            # Repeated timestamps must fail closed instead of feeding the strategy.
            with self.assertRaises(RuntimeError):
                main.fetch_market(1)

    def test_old_simulator_state_migrates_without_erasing_balance_or_loss(self):
        today = main.datetime.now().astimezone().date().isoformat()
        trades = [
            {"time": f"{today}T10:00:00+01:00", "pnl": -2.0},
            {"time": f"{today}T10:10:00+01:00", "pnl": -2.5},
            {"time": f"{today}T10:20:00+01:00", "pnl": -2.46},
        ]
        self.state_file.write_text(json.dumps({
            "initial": 1000.0, "cash": 993.04, "position": None,
            "trades": trades, "last_processed_candle": 1_700_000_000,
        }), encoding="utf-8")
        acct = main.PaperAccount()
        self.assertAlmostEqual(acct.cash, 993.04, places=2)
        self.assertEqual(len(acct.trades), 3)
        self.assertEqual(acct.consecutive_losses, 3)
        self.assertAlmostEqual(acct.daily_start_equity, 1000.0, places=2)
        self.assertGreaterEqual(acct.today_pnl(), -7.0)

    def test_paper_engine_does_not_repeat_a_persistent_bullish_signal(self):
        acct = main.PaperAccount()
        candles = self.sample_candles(120)
        ind = {
            "ema12": [99.0] * 120,
            "ema26": [99.5] * 120,
            "ema50": [98.0] * 120,
            "rsi14": [55.0] * 120,
            "atr14": [1.0] * 120,
            "adx14": [25.0] * 120,
            "macd_hist": [0.4] * 120,
        }
        ind["macd_hist"][119] = 0.5
        ind["ema50"][115] = 98.0
        ind["ema50"][119] = 99.0
        ind["ema12"][118] = 99.0
        ind["ema26"][118] = 99.5
        ind["ema12"][119] = 100.0
        ind["ema26"][119] = 99.5
        candles[119]["open"] = 99.9
        candles[119]["close"] = 100.0
        candles[119]["low"] = 99.7
        candles[119]["high"] = 100.1
        acct.bot_running = True
        message = acct.evaluate(100.0, candles[-1], ind, candles,
                                bid=99.99, ask=100.01, spread_pct=0.02)
        self.assertIn("Paper BUY", message)
        self.assertIsNotNone(acct.position)
        acct.close_position(100.0, "unit test exit", candles[-1]["time"])
        self.assertIsNone(acct.position)

        # Nine candles later the fast EMA is still above the slow EMA, but no new
        # crossover exists. The previous trend must not trigger a second entry.
        for n in range(1, 10):
            prev = candles[-1]
            close = 100.0 + n * 0.02
            candles.append({"time": prev["time"] + 60, "open": close - 0.01,
                            "high": close + 0.2, "low": close - 0.01,
                            "close": close, "volume": 10.0})
            for key, value in (("ema12", 100.0 + n * 0.01), ("ema26", 99.5),
                               ("ema50", 99.0), ("rsi14", 55.0), ("atr14", 1.0),
                               ("adx14", 25.0), ("macd_hist", 0.5)):
                ind[key].append(value)
        acct.evaluate(candles[-1]["close"], candles[-1], ind, candles,
                      bid=candles[-1]["close"] - 0.01,
                      ask=candles[-1]["close"] + 0.01, spread_pct=0.02)
        self.assertIsNone(acct.position)
        self.assertEqual(len(acct.trades), 1)

    def test_entry_requires_a_fresh_bullish_cross_and_filters(self):
        candles = self.sample_candles(120)
        ind = {
            "ema12": [99.0] * 120,
            "ema26": [99.5] * 120,
            "ema50": [98.0] * 120,
            "rsi14": [55.0] * 120,
            "atr14": [1.0] * 120,
            "adx14": [25.0] * 120,
            "macd_hist": [0.4] * 120,
        }
        ind["macd_hist"][119] = 0.5
        ind["ema50"][115] = 98.0
        ind["ema50"][119] = 99.0
        ind["ema12"][118] = 99.0
        ind["ema26"][118] = 99.5
        ind["ema12"][119] = 100.0
        ind["ema26"][119] = 99.5
        candles[119]["open"] = 99.9
        candles[119]["close"] = 100.0
        candles[119]["low"] = 99.7
        candles[119]["high"] = 100.1
        candles[119]["volume"] = 10.0
        setup, _reason = main.entry_setup_at(candles, ind, 119)
        self.assertTrue(setup)
        # Same bullish regime is not a second crossover.
        ind["ema12"][111:119] = [100.0] * 8
        candles[119].update({"open": 100.0, "close": 100.1, "low": 100.0, "high": 100.2})
        setup_again, reason = main.entry_setup_at(candles, ind, 119)
        self.assertFalse(setup_again)
        self.assertIn("cross", reason.lower())

    def test_paused_bot_does_not_consume_a_live_one_minute_setup(self):
        acct = main.PaperAccount()
        candles = self.sample_candles(120)
        ind = {
            "ema12": [99.0] * 120, "ema26": [99.5] * 120,
            "ema50": [98.0] * 120, "rsi14": [55.0] * 120,
            "atr14": [1.0] * 120, "adx14": [25.0] * 120,
            "macd_hist": [0.4] * 120,
        }
        ind["ema12"][118] = 99.0; ind["ema26"][118] = 99.5
        ind["ema12"][119] = 100.0; ind["ema26"][119] = 99.5
        ind["ema50"][115] = 98.0; ind["ema50"][119] = 99.0
        ind["macd_hist"][119] = 0.5
        candles[119].update({"open": 99.9, "close": 100.0, "low": 99.7,
                             "high": 100.1, "volume": 10.0})

        self.assertFalse(acct.bot_running)
        paused = acct.evaluate(100.0, candles[-1], ind, candles,
                               bid=99.99, ask=100.01, spread_pct=0.02)
        self.assertIsNone(paused)
        self.assertEqual(acct.last_processed_candle, 0.0)
        self.assertIsNone(acct.position)

        acct.bot_running = True
        resumed = acct.evaluate(100.0, candles[-1], ind, candles,
                                bid=99.99, ask=100.01, spread_pct=0.02)
        self.assertIn("Paper BUY", resumed)
        self.assertIsNotNone(acct.position)

    def test_pullback_reclaim_can_enter_without_a_new_ema_cross(self):
        candles = self.sample_candles(120)
        ind = {
            "ema12": [100.0] * 120, "ema26": [99.5] * 120,
            "ema50": [98.0] * 120, "rsi14": [55.0] * 120,
            "atr14": [1.0] * 120, "adx14": [25.0] * 120,
            "macd_hist": [0.5] * 120,
        }
        ind["ema50"][115] = 97.5; ind["ema50"][119] = 99.0
        candles[118]["close"] = 99.8
        candles[119].update({"open": 99.9, "close": 100.2, "low": 99.5,
                             "high": 100.3, "volume": 12.0})
        setup, reason = main.entry_setup_at(candles, ind, 119)
        self.assertTrue(setup, reason)
        self.assertIn("pullback reclaim", reason)

    def test_resolve_eur_crypto_pairs_uses_online_allowlisted_markets(self):
        catalog = {
            "XXBTZEUR": {"altname": "XBTEUR", "wsname": "XBT/EUR", "status": "online"},
            "XETHZEUR": {"altname": "ETHEUR", "wsname": "ETH/EUR", "status": "online"},
            "SOLEUR": {"altname": "SOLEUR", "wsname": "SOL/EUR", "status": "online"},
            "XXRPZEUR": {"altname": "XRPEUR", "wsname": "XRP/EUR", "status": "online"},
            "ADAEUR": {"altname": "ADAEUR", "wsname": "ADA/EUR", "status": "online"},
            "XDGZEUR": {"altname": "XDGEUR", "wsname": "XDG/EUR", "status": "online"},
            "XXBTZUSD": {"altname": "XBTUSD", "wsname": "XBT/USD", "status": "online"},
            "XLTCZEUR": {"altname": "LTCEUR", "wsname": "LTC/EUR", "status": "online"},
            "XETHZEUR_DISABLED": {"altname": "ETHEUR2", "wsname": "ETH/EUR", "status": "cancel_only"},
        }
        resolved = main.resolve_eur_crypto_pairs(catalog)
        self.assertEqual(set(resolved), {"BTC", "ETH", "SOL", "XRP", "ADA", "DOGE"})
        self.assertEqual(resolved["BTC"]["pair"], "XBTEUR")
        self.assertEqual(resolved["DOGE"]["pair"], "XDGEUR")

    def test_open_position_records_the_selected_altcoin(self):
        acct = main.PaperAccount()
        message = acct.open_position(100.0, 1.0, "ranked setup", spread_pct=0.05,
                                    candle_time=1_700_000_000, asset_symbol="SOL", asset_name="Solana")
        self.assertIn("SOL", message)
        self.assertEqual(acct.position["asset_symbol"], "SOL")
        self.assertEqual(acct.position["asset_name"], "Solana")
        blocked = acct.open_position(50.0, 0.5, "second setup", spread_pct=0.05,
                                     candle_time=1_700_000_060, asset_symbol="ETH", asset_name="Ethereum")
        self.assertIn("already open", blocked.lower())
        acct.close_position(101.0, "test exit", 1_700_000_060)
        self.assertEqual(acct.trades[-1]["asset_symbol"], "SOL")

    def test_fill_missing_minute_candles_for_chart_and_indicators(self):
        candles = [
            {"time": 1000.0, "open": 10.0, "high": 10.2, "low": 9.9, "close": 10.1, "volume": 5.0},
            {"time": 1180.0, "open": 10.2, "high": 10.3, "low": 10.0, "close": 10.25, "volume": 7.0},
        ]
        fixed = main.normalize_candle_gaps(candles, 60)
        self.assertEqual([c["time"] for c in fixed], [1000.0, 1060.0, 1120.0, 1180.0])
        self.assertEqual(fixed[1]["volume"], 0.0)
        self.assertEqual(fixed[2]["open"], 10.1)
        self.assertEqual(fixed[-1]["close"], 10.25)

    def test_market_price_format_keeps_small_coin_precision(self):
        self.assertEqual(main.format_market_price(0.54321), "0.54321")
        self.assertEqual(main.format_market_price(0.000012345), "0.0000123")
        self.assertEqual(main.format_market_price(43740.7), "43,740.70")

    def test_paper_engine_executes_a_valid_breakout_for_an_altcoin(self):
        acct = main.PaperAccount()
        candles = self.sample_candles(120)
        ind = {
            "ema12": [99.0] * 120, "ema26": [98.7] * 120,
            "ema50": [98.0] * 120, "rsi14": [58.0] * 120,
            "atr14": [0.5] * 120, "adx14": [16.0] * 120,
            "macd_hist": [0.2] * 120,
        }
        previous_high = max(c["high"] for c in candles[114:119])
        close = previous_high + 0.25
        for j in range(108, 120):
            ind["ema50"][j] = close - 1.35 + (j - 119) * 0.01
            ind["ema12"][j] = close - 0.35 + (j - 119) * 0.02
            ind["ema26"][j] = close - 0.85 + (j - 119) * 0.015
        ind["ema12"][118] = candles[118]["close"] - 0.10
        ind["ema26"][118] = ind["ema12"][118] - 0.50
        candles[119].update({"open": previous_high + 0.01, "close": close,
                             "low": previous_high - 0.03, "high": previous_high + 0.30,
                             "volume": 20.0})
        acct.bot_running = True
        message = acct.evaluate(close, candles[-1], ind, candles,
                                bid=close * 0.9995, ask=close * 1.0005,
                                spread_pct=0.10, asset_symbol="SOL", asset_name="Solana")
        self.assertIn("Paper BUY SOL", message)
        self.assertIsNotNone(acct.position)
        self.assertEqual(acct.position["asset_symbol"], "SOL")
        self.assertGreater(acct.position["qty"], 0)

    def test_confirmed_short_range_breakout_can_create_a_buy_setup(self):
        candles = self.sample_candles(120)
        ind = {
            "ema12": [99.0] * 120, "ema26": [98.7] * 120,
            "ema50": [98.0] * 120, "rsi14": [58.0] * 120,
            "atr14": [0.5] * 120, "adx14": [16.0] * 120,
            "macd_hist": [0.2] * 120,
        }
        previous_high = max(c["high"] for c in candles[114:119])
        close = previous_high + 0.25
        for j in range(108, 120):
            ind["ema50"][j] = close - 1.35 + (j - 119) * 0.01
            ind["ema12"][j] = close - 0.35 + (j - 119) * 0.02
            ind["ema26"][j] = close - 0.85 + (j - 119) * 0.015
        ind["ema12"][118] = candles[118]["close"] - 0.10
        ind["ema26"][118] = ind["ema12"][118] - 0.50
        candles[119].update({"open": previous_high + 0.01, "close": close,
                             "low": previous_high - 0.03, "high": previous_high + 0.30,
                             "volume": 20.0})
        setup, reason = main.entry_setup_at(candles, ind, 119)
        self.assertTrue(setup, reason)
        self.assertIn("breakout", reason.lower())

    def test_entry_is_blocked_without_trend_strength_or_macd_confirmation(self):
        candles = self.sample_candles(120)
        ind = {
            "ema12": [99.0] * 120, "ema26": [99.5] * 120,
            "ema50": [98.0] * 120, "rsi14": [55.0] * 120,
            "atr14": [1.0] * 120, "adx14": [25.0] * 120,
            "macd_hist": [0.4] * 120,
        }
        ind["ema50"][119] = 99.0
        ind["ema12"][118] = 99.0; ind["ema26"][118] = 99.5
        ind["ema12"][119] = 100.0; ind["ema26"][119] = 99.5
        candles[119].update({"open": 99.9, "close": 100.0, "low": 99.7, "high": 100.1})
        ind["adx14"][119] = 12.0
        ind["macd_hist"][119] = -0.1
        setup, reason = main.entry_setup_at(candles, ind, 119)
        self.assertFalse(setup)
        self.assertIn("Entry score", reason)
        self.assertIn("MACD", reason)

    def test_daily_loss_circuit_closes_position_and_pauses_bot(self):
        acct = main.PaperAccount()
        acct.position = {
            "qty": 2.0, "entry": 100.0, "stop": 1.0, "take": 200.0,
            "high": 100.0, "entry_fee": 0.1, "last_price": 100.0,
            "opened": main.now_iso(), "reason": "test",
        }
        acct.cash = 800.0
        acct.daily_start_equity = 1000.0
        acct.bot_running = True
        candles = self.sample_candles(120)
        ind = main.calculate_indicators(candles)
        msg = acct.evaluate(70.0, candles[-1], ind, candles, bid=70.0, ask=70.1, spread_pct=0.14)
        self.assertIn("Daily equity-loss circuit breaker", msg)
        self.assertIsNone(acct.position)
        self.assertFalse(acct.bot_running)

    def test_backtest_runs_chronologically_and_reports_holdout(self):
        candles = self.sample_candles(300)
        fake = SimpleNamespace(account=main.PaperAccount())
        result = main.App.backtest(fake, candles)
        self.assertIn("out_sample_return", result)
        self.assertIn("out_sample_max_dd", result)
        self.assertGreaterEqual(result["count"], 0)
        self.assertTrue(math.isfinite(result["return_pct"]))
        self.assertEqual(result["initial"], 1000.0)


class UpdaterTests(unittest.TestCase):
    def test_semver_release_comparison(self):
        self.assertTrue(updater.is_newer_version("v1.3.0", "1.1.9"))
        self.assertFalse(updater.is_newer_version("1.3.0", "1.3.0"))
        with self.assertRaises(ValueError):
            updater.version_parts("latest")

    def test_repository_must_be_owner_and_name(self):
        self.assertEqual(updater.validate_repo("my-owner/my-app"), ("my-owner", "my-app"))
        for bad in ("", "owner", "owner/name/extra", "../name", "owner/..", "https://github.com/x/y"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                updater.validate_repo(bad)

    def test_archive_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            archive = root / "bad.zip"
            staging = root / "stage"
            staging.mkdir()
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("../main.py", "x")
            with self.assertRaises(RuntimeError):
                updater._extract_allowlisted(archive, staging, "1.3.0")

    def test_download_verifies_github_sha256_digest(self):
        payload = b"verified-release-content"
        expected = "sha256:" + hashlib.sha256(payload).hexdigest()

        class FakeResponse:
            def __init__(self):
                self._read = False
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def geturl(self):
                return "https://release-assets.githubusercontent.com/asset"
            def read(self, size=-1):
                if self._read:
                    return b""
                self._read = True
                return payload

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "release.zip"
            with patch.object(updater.urllib.request, "urlopen", return_value=FakeResponse()):
                updater._download_verified(
                    "https://github.com/acme/paperlab/releases/download/v1.3.0/file.zip",
                    expected, dest,
                )
            self.assertEqual(dest.read_bytes(), payload)

    def test_full_update_preserves_simulator_data_and_rolls_out_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            target = root / "installed-app"
            home.mkdir(); target.mkdir()
            (home / ".local" / "share" / "kingseal-btc-paperlab").mkdir(parents=True)
            data_dir = home / ".local" / "share" / "kingseal-btc-paperlab"
            state_file = data_dir / "state.json"
            state_file.write_text('{"cash":993.04,"trades":[]}', encoding="utf-8")

            old_files = {
                "main.py": 'APP_VERSION = "1.1.0"\n',
                "updater.py": "old updater\n",
                "run.sh": "#!/bin/sh\nexit 0\n",
                "install_desktop.sh": "#!/bin/sh\nexit 0\n",
                "README.md": "Old release\n",
                "VERSION": "1.1.0\n",
            }
            for name, body in old_files.items():
                path = target / name
                path.write_text(body, encoding="utf-8")
            archive = root / "new.zip"
            new_files = dict(old_files)
            new_files["main.py"] = 'APP_VERSION = "1.3.0"\n'
            new_files["VERSION"] = "1.3.0\n"
            new_files["README.md"] = "New release\n"
            new_files["release.sh"] = "#!/bin/sh\nexit 0\n"
            with zipfile.ZipFile(archive, "w") as zf:
                for name, body in new_files.items():
                    zf.writestr(name, body)

            def fake_download(_url, _digest, destination):
                destination.write_bytes(archive.read_bytes())

            with patch.object(updater.Path, "home", return_value=home), \
                 patch.object(updater, "_download_verified", side_effect=fake_download), \
                 patch.object(updater, "_wait_for_parent_exit"), \
                 patch.object(updater, "fetch_latest_release", return_value={
                     "version": "1.3.0",
                     "download_url": "https://github.com/acme/paperlab/releases/download/v1.3.0/file.zip",
                     "digest": "sha256:" + "0" * 64,
                 }), \
                 patch.object(updater.subprocess, "run") as refresh_desktop, patch.object(updater.subprocess, "Popen") as launch:
                updater.apply_update(
                    "acme/paperlab", "1.3.0",
                    "https://github.com/acme/paperlab/releases/download/v1.3.0/file.zip",
                    "sha256:" + "0" * 64, target, 0,
                )

            self.assertIn('APP_VERSION = "1.3.0"', (target / "main.py").read_text())
            self.assertEqual((target / "VERSION").read_text().strip(), "1.3.0")
            self.assertEqual(state_file.read_text(), '{"cash":993.04,"trades":[]}')
            self.assertTrue((data_dir / "last-update.json").is_file())
            self.assertTrue(list((data_dir / "update-backups").iterdir()))
            refresh_desktop.assert_called_once()
            launch.assert_called_once()

    def test_release_archive_contains_only_expected_flat_files(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            archive = Path(td) / "release.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                for name in sorted(updater.REQUIRED_FILES):
                    zf.write(root / name, name)
            staging = Path(td) / "staging"
            staging.mkdir()
            written = updater._extract_allowlisted(archive, staging, "1.6.0")
            self.assertTrue(updater.REQUIRED_FILES.issubset(written))


if __name__ == "__main__":
    unittest.main()
