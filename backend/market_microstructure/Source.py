from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import os
from typing import Any

import numpy as np
import pandas as pd
import urllib3
import requests
import yfinance as yf


BINANCE_BASE_URL = "https:/" \
"/api.binance.com"
BINANCE_US_BASE_URL = "https://api.binance.us"
COINBASE_BASE_URL = "https://api.coinbase.com"
params = {"level": 2}  # level 2 = aggregated, level 3 = full order book
YAHOO_COMMODITY_TICKERS = {
    "XAU/USD": "GC=F",
    "GOLD": "GC=F",
}


class MarketDataError(RuntimeError):
    pass


@dataclass(frozen=True)
class OrderBookLevel:
    price: float
    quantity: float


@dataclass(frozen=True)
class Trade:
    trade_id: int
    price: float
    quantity: float
    timestamp_ms: int
    side: str


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    bids: list[OrderBookLevel]
    asks: list[OrderBookLevel]
    trades: list[Trade]
    # True jika snapshot dibuat dari proxy (mis. yfinance) dan bukan order book/tape asli exchange.
    is_proxy_data: bool = False
    proxy_note: str | None = None


class BinanceClient:
    def __init__(self, timeout_seconds: float = 8.0, base_url: str = BINANCE_BASE_URL):
        self.timeout_seconds = timeout_seconds
        self.base_url = base_url
        self.fallback_to_yfinance = os.getenv("CRYPTO_FALLBACK_TO_YFINANCE", "true").strip().lower() not in {
            "0",
            "false",
            "no",
        }

    def snapshot(self, symbol: str, limit: int = 100, trade_limit: int = 100) -> MarketSnapshot:
        normalized_symbol = symbol.upper().replace("/", "")
        try:
            depth_payload = self._get("/api/v3/depth", {"symbol": normalized_symbol, "limit": limit})
            trades_payload = self._get(
                "/api/v3/aggTrades",
                {"symbol": normalized_symbol, "limit": trade_limit},
            )
            return MarketSnapshot(
                symbol=normalized_symbol,
                bids=[OrderBookLevel(float(price), float(qty)) for price, qty in depth_payload["bids"]],
                asks=[OrderBookLevel(float(price), float(qty)) for price, qty in depth_payload["asks"]],
                trades=[
                    Trade(
                        trade_id=int(item["a"]),
                        price=float(item["p"]),
                        quantity=float(item["q"]),
                        timestamp_ms=int(item["T"]),
                        side="sell" if bool(item["m"]) else "buy",
                    )
                    for item in trades_payload
                ],
            )
        except (MarketDataError, KeyError, ValueError, TypeError) as exc:
            if not self.fallback_to_yfinance:
                raise

            # Binance pair di UI biasanya BTCUSDT; yfinance proxy pakai ticker seperti "BTC-USD".
            # Untuk pasangan Binance yang berbentuk {BASE}USDT, kita ubah jadi {BASE}-USD.
            base = normalized_symbol.replace("USDT", "").replace("-", "")
            proxy_symbol = f"{base}-USD"
            return YahooFinanceCryptoProxyClient().snapshot(
                symbol=proxy_symbol,
                limit=limit,
                trade_limit=trade_limit,
            )

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        headers = {
            "User-Agent": "private-market-microstructure-dashboard",
            "Accept": "application/json",
        }
        response = requests.get(
            f"{self.base_url}{path}",
            params=params,
            timeout=self.timeout_seconds,
            headers=headers,
            allow_redirects=False,
        )
        if 300 <= response.status_code < 400:
            raise MarketDataError(
                f"Binance request redirected/blocked (HTTP {response.status_code}). "
                f"Location={response.headers.get('location')}"
            )
        if response.status_code != 200:
            raise MarketDataError(
                f"Binance request failed: HTTP {response.status_code} {response.text[:250]}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise MarketDataError(
                f"Binance response not JSON (HTTP {response.status_code}, content-type={response.headers.get('content-type')}). "
                f"Body head={response.text[:200]!r}"
            ) from exc


class BinanceUsClient(BinanceClient):
    def __init__(self, timeout_seconds: float = 8.0):
        super().__init__(timeout_seconds=timeout_seconds, base_url=BINANCE_US_BASE_URL)


class CoinbaseClient:
    # Untuk kasus environment lokal (mis. proxy/corporate SSL inspection) yang sertifikatnya
    # tidak cocok dengan hostname, kita izinkan retry dengan verify=False sebagai fallback.
    # Default tetap aman (verify=True), bisa diubah lewat env var.
    DEFAULT_VERIFY_SSL = os.getenv("COINBASE_VERIFY_SSL", "true").strip().lower() not in {"0", "false", "no"}
    FALLBACK_TO_BINANCE = os.getenv("COINBASE_FALLBACK_TO_BINANCE", "true").strip().lower() not in {
        "0",
        "false",
        "no",
    }
    FALLBACK_TO_YFINANCE = os.getenv("CRYPTO_FALLBACK_TO_YFINANCE", "true").strip().lower() not in {
        "0",
        "false",
        "no",
    }

    def __init__(self, timeout_seconds: float = 8.0):
        self.timeout_seconds = timeout_seconds

    def snapshot(self, symbol: str, limit: int = 100, trade_limit: int = 100) -> MarketSnapshot:
        normalized_symbol = symbol.upper().replace("/", "-")
        try:
            book_payload = self._get(
                "/api/v3/brokerage/market/product_book",
                {"product_id": normalized_symbol, "limit": limit},
            )
            trades_payload = self._get(
                f"/api/v3/brokerage/market/products/{normalized_symbol}/ticker",
                {"limit": trade_limit},
            )

            pricebook = book_payload["pricebook"]
            bids = [
                OrderBookLevel(float(item["price"]), float(item["size"]))
                for item in pricebook["bids"][:limit]
            ]
            asks = [
                OrderBookLevel(float(item["price"]), float(item["size"]))
                for item in pricebook["asks"][:limit]
            ]
            trades = [
                Trade(
                    trade_id=int(item["trade_id"]),
                    price=float(item["price"]),
                    quantity=float(item["size"]),
                    timestamp_ms=int(
                        datetime.fromisoformat(item["time"].replace("Z", "+00:00")).timestamp() * 1000
                    ),
                    side=str(item["side"]).lower(),
                )
                for item in trades_payload.get("trades", [])
            ]
            return MarketSnapshot(symbol=normalized_symbol, bids=bids, asks=asks, trades=trades)
        except (MarketDataError, KeyError, ValueError, TypeError) as exc:
            if not self.FALLBACK_TO_BINANCE and not self.FALLBACK_TO_YFINANCE:
                raise

            # Jika Coinbase terblokir/redirect/HTML, fallback ke Binance biar dashboard tetap jalan.
            mapped = self._coinbase_to_binance_symbol(normalized_symbol)
            try:
                return BinanceClient(timeout_seconds=self.timeout_seconds).snapshot(
                    symbol=mapped,
                    limit=limit,
                    trade_limit=trade_limit,
                )
            except Exception:
                if not self.FALLBACK_TO_YFINANCE:
                    raise

                # yfinance proxy tersedia lebih luas dibanding endpoint order-book publik.
                return YahooFinanceCryptoProxyClient().snapshot(
                    symbol=normalized_symbol,  # contoh: "BTC-USD"
                    limit=limit,
                    trade_limit=trade_limit,
                )

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        headers = {
            "User-Agent": "private-market-microstructure-dashboard",
            "Accept": "application/json",
        }
        try:
            verify_ssl = self.DEFAULT_VERIFY_SSL
            response = requests.get(
                f"{COINBASE_BASE_URL}{path}",
                params=params,
                timeout=self.timeout_seconds,
                headers=headers,
                verify=verify_ssl,
                allow_redirects=False,
            )
        except requests.exceptions.SSLError as exc:
            # Retry sekali saja jika verify SSL aktif, untuk mengatasi mismatch sertifikat/hostname.
            if self.DEFAULT_VERIFY_SSL:
                try:
                    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                    response = requests.get(
                        f"{COINBASE_BASE_URL}{path}",
                        params=params,
                        timeout=self.timeout_seconds,
                        headers=headers,
                        verify=False,
                        allow_redirects=False,
                    )
                except requests.RequestException as exc2:
                    raise MarketDataError(
                        f"Coinbase SSL connection failed (retry verify=False juga gagal): {exc2}"
                    ) from exc2
            else:
                raise MarketDataError(f"Coinbase SSL connection failed: {exc}") from exc
        except requests.RequestException as exc:
            raise MarketDataError(f"Coinbase connection failed: {exc}") from exc

        # Kalau redirect (mis. diblokir gateway/proxy), biasanya body-nya HTML.
        if 300 <= response.status_code < 400:
            location = response.headers.get("location")
            raise MarketDataError(
                f"Coinbase request redirected/blocked (HTTP {response.status_code}). Location={location}"
            )
        if response.status_code != 200:
            raise MarketDataError(
                f"Coinbase request failed: HTTP {response.status_code} {response.text[:250]}"
            )

        try:
            return response.json()
        except ValueError as exc:
            content_type = response.headers.get("content-type")
            raise MarketDataError(
                f"Coinbase response not JSON (HTTP {response.status_code}, content-type={content_type}). "
                f"Body head={response.text[:200]!r}"
            ) from exc

    @staticmethod
    def _coinbase_to_binance_symbol(coinbase_symbol: str) -> str:
        # Coinbase crypto pairs umumnya "BTC-USD". Binance umumnya "BTCUSDT".
        base = coinbase_symbol.upper().replace("/", "-")
        if "-" in base:
            base = base.split("-")[0]
        return f"{base}USDT"


class YahooFinanceCommodityClient:
    def snapshot(self, symbol: str, limit: int = 100, trade_limit: int = 100) -> MarketSnapshot:
        normalized_symbol = symbol.upper()
        ticker = YAHOO_COMMODITY_TICKERS.get(normalized_symbol, normalized_symbol)
        data = yf.download(
            ticker,
            period="2d",
            interval="1m",
            progress=False,
            auto_adjust=False,
            threads=False,
        )
        if data.empty:
            data = yf.download(
                ticker,
                period="5d",
                interval="5m",
                progress=False,
                auto_adjust=False,
                threads=False,
            )
        if data.empty:
            raise MarketDataError(f"Yahoo Finance tidak mengembalikan data untuk {symbol} ({ticker}).")

        frame = flatten_yfinance_frame(data).dropna(subset=["Close"])
        if frame.empty:
            raise MarketDataError(f"Yahoo Finance data untuk {symbol} tidak punya harga Close yang valid.")

        latest = frame.iloc[-1]
        close = float(latest["Close"])
        recent = frame.tail(max(30, min(len(frame), trade_limit)))
        range_proxy = float((recent["High"] - recent["Low"]).replace(0, float("nan")).dropna().mean() or close * 0.001)
        spread = max(range_proxy * 0.08, close * 0.0001)
        step = max(spread / 2, range_proxy / 10, close * 0.00005)
        volume_proxy = float(recent["Volume"].replace(0, float("nan")).dropna().mean() or 100)
        levels = min(limit, 100)

        bids = [
            OrderBookLevel(close - spread / 2 - (index * step), volume_proxy / (index + 1))
            for index in range(levels)
        ]
        asks = [
            OrderBookLevel(close + spread / 2 + (index * step), volume_proxy / (index + 1))
            for index in range(levels)
        ]
        trades = [
            Trade(
                trade_id=int(timestamp.timestamp() * 1000),
                price=float(row["Close"]),
                quantity=float(row["Volume"] if row["Volume"] > 0 else max(abs(row["Close"] - row["Open"]), step) / step),
                timestamp_ms=int(timestamp.timestamp() * 1000),
                side="buy" if row["Close"] >= row["Open"] else "sell",
            )
            for timestamp, row in recent.tail(trade_limit).iterrows()
        ]
        return MarketSnapshot(
            symbol=f"{normalized_symbol} ({ticker})",
            bids=bids,
            asks=asks,
            trades=trades,
            is_proxy_data=True,
            proxy_note="Yahoo Finance OHLC/volume proxy (no real order book/tape).",
        )


class YahooFinanceCryptoProxyClient:
    """
    Proxy sederhana untuk crypto (bukan full order book).
    Tujuan utamanya: jika exchange APIs diblokir/redirect di jaringan lokal,
    dashboard tetap bisa jalan memakai OHLC/volume dari yfinance.
    """

    def snapshot(self, symbol: str, limit: int = 100, trade_limit: int = 100) -> MarketSnapshot:
        normalized_symbol = symbol.upper().replace("/", "-")
        ticker = normalized_symbol

        data = yf.download(
            ticker,
            period="2d",
            interval="1m",
            progress=False,
            auto_adjust=False,
            threads=False,
        )
        if data.empty:
            data = yf.download(
                ticker,
                period="5d",
                interval="5m",
                progress=False,
                auto_adjust=False,
                threads=False,
            )
        if data.empty:
            raise MarketDataError(f"Yahoo Finance tidak mengembalikan data untuk {symbol} ({ticker}).")

        frame = flatten_yfinance_frame(data).copy()
        required = {"Open", "High", "Low", "Close", "Volume"}
        missing = required - set(frame.columns)
        if missing:
            raise MarketDataError(f"Yahoo Finance data untuk {symbol} kurang kolom: {sorted(missing)}")

        # Pastikan numerik dan buang bar yang invalid.
        for col in ["Open", "High", "Low", "Close", "Volume"]:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
        if frame.empty:
            raise MarketDataError(f"Yahoo Finance data untuk {symbol} tidak punya OHLC yang valid.")

        # Pakai subset terakhir untuk estimasi parameter.
        lookback = int(min(len(frame), 120))
        recent_all = frame.tail(lookback)

        mid = float(recent_all["Close"].iloc[-1])
        close_series = recent_all["Close"].astype(float)
        returns = np.log(close_series / close_series.shift(1)).replace([np.inf, -np.inf], np.nan).dropna()
        vol = float(returns.tail(60).std()) if len(returns) >= 5 else 0.001

        high = recent_all["High"].astype(float)
        low = recent_all["Low"].astype(float)
        prev_close = close_series.shift(1)
        tr = np.maximum(
            high - low,
            np.maximum((high - prev_close).abs(), (low - prev_close).abs()),
        )
        atr = float(pd.Series(tr).tail(60).mean()) if len(tr) else mid * 0.001

        # Estimasi spread (dalam satuan harga) berbasis volatilitas & ATR.
        spread_bps_from_vol = vol * 10000.0 * 0.8
        spread_bps_from_atr = (atr / mid) * 10000.0 * 0.5 if mid else 0
        spread_bps = max(1.0, spread_bps_from_vol, spread_bps_from_atr)
        spread = max(mid * (spread_bps / 10000.0), mid * 0.00005)  # minimum spread 0.5 bps

        # Langkah antar level harga: naik seiring volatilitas, tapi tetap terkontrol.
        step = max(spread / 6.0, mid * vol * 0.03, atr * 0.02)

        levels = int(min(limit, 100))

        # Kuantisasi total depth dari volume (jika volume 0, yfinance sering ngasih 0 -> gunakan default).
        vol_series = recent_all["Volume"].replace(0, np.nan).dropna()
        vol_mean = float(vol_series.tail(60).mean()) if len(vol_series) else 100.0
        depth_base_qty = max(vol_mean, 1.0)

        # Distribusi quantity menurun eksponensial terhadap jarak dari mid.
        alpha = 1.2 / max(levels, 1) * 2.0  # ~0.08-0.12 untuk levels umum
        weights = np.exp(-alpha * np.arange(levels, dtype=float))
        weights_sum = float(weights.sum()) if float(weights.sum()) else 1.0

        # Total kuantitas: disetel supaya skala OTT/quote_activity mirip data trade tape proxy.
        total_qty = depth_base_qty * 3.0 * (levels / 25.0)

        # Momentum proxy untuk membuat bid/ask depth tidak simetris.
        # Ini membuat metrik seperti LOB imbalance dan VPIN tidak selalu nol.
        if len(recent_all) >= 5:
            momentum = float((close_series.iloc[-1] - close_series.iloc[0]) / close_series.iloc[0])
        else:
            momentum = 0.0
        depth_bias = float(np.clip(momentum * 5.0, -0.35, 0.35))  # -0.35..+0.35
        bid_total_qty = max(total_qty * (1.0 + depth_bias), 1e-12)
        ask_total_qty = max(total_qty * (1.0 - depth_bias), 1e-12)

        tape_bias = float(np.clip(momentum * 3.0, -0.35, 0.35))

        bids = []
        asks = []
        for i in range(levels):
            bid_qty = bid_total_qty * float(weights[i]) / weights_sum
            ask_qty = ask_total_qty * float(weights[i]) / weights_sum
            bids.append(OrderBookLevel(mid - spread / 2.0 - i * step, bid_qty))
            asks.append(OrderBookLevel(mid + spread / 2.0 + i * step, ask_qty))

        # Bentuk trade tape dari OHLC terakhir.
        n_trades = int(min(trade_limit, len(recent_all)))
        recent_trades = recent_all.tail(max(n_trades, 5))
        trades = []
        for ts, row in recent_trades.tail(trade_limit).iterrows():
            o = float(row["Open"])
            c = float(row["Close"])
            h = float(row["High"])
            l = float(row["Low"])
            volume = float(row["Volume"]) if row["Volume"] == row["Volume"] else 0.0

            # Trade price pakai midpoint candle untuk mengurangi bias ke close/open.
            price = (o + c) / 2.0

            # Jika volume tersedia, skala sedikit agar kuantitas tetap sebanding dengan depth proxy.
            if volume > 0:
                quantity = volume * (total_qty / max(depth_base_qty, 1.0)) * 0.03
            else:
                candle_move = abs(c - o)
                quantity = max(candle_move, step) / step

            side = "buy" if c >= o else "sell"
            # Tambahkan bias order-flow proxy agar buy vs sell volume berbeda.
            if side == "buy":
                quantity *= (1.0 + tape_bias)
            else:
                quantity *= (1.0 - tape_bias)
            quantity = max(float(quantity), 1e-12)
            trades.append(
                Trade(
                    trade_id=int(ts.timestamp() * 1000),
                    price=float(price),
                    quantity=float(quantity),
                    timestamp_ms=int(ts.timestamp() * 1000),
                    side=side,
                )
            )

        return MarketSnapshot(
            symbol=normalized_symbol,
            bids=bids,
            asks=asks,
            trades=trades,
            is_proxy_data=True,
            proxy_note="yfinance OHLC/volume proxy (synthetic depth & trade tape; volatility/ATR calibrated).",
        )


def flatten_yfinance_frame(data):
    frame = data.copy()
    if hasattr(frame.columns, "nlevels") and frame.columns.nlevels > 1:
        frame.columns = [column[0] for column in frame.columns]
    return frame