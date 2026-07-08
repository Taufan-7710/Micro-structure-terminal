from __future__ import annotations

import logging
import asyncio
from typing import Any
from fastapi import FastAPI, HTTPException, Query, Header, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.encoders import jsonable_encoder
import io
import csv
from pydantic import BaseModel

from market_microstructure.binance import (
    BinanceClient,
    BinanceUsClient,
    CoinbaseClient,
    MarketDataError,
    YahooFinanceCommodityClient,
    MarketSnapshot,
    Trade
)
from market_microstructure.metrics import (
    MicrostructureMetrics,
    build_institutional_signal,
    calculate_metrics,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Private Market Microstructure API")

# Enable CORS for the React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust in production
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class MarketState:
    def __init__(self):
        self.history: list[MicrostructureMetrics] = []
        self.previous_snapshot: MarketSnapshot | None = None
        self.rolling_trades: list[Trade] = []
        self.known_trade_ids: set[int] = set()

# Global state to hold data per symbol
MARKET_STATES: dict[str, MarketState] = {}


def get_state(key: str) -> MarketState:
    if key not in MARKET_STATES:
        MARKET_STATES[key] = MarketState()
    return MARKET_STATES[key]


def reset_state(key: str) -> None:
    if key in MARKET_STATES:
        MARKET_STATES[key] = MarketState()


def market_options() -> dict[str, dict[str, list[str]]]:
    return {
        "Crypto": {
            "Coinbase": ["BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "DOGE-USD"],
            "Binance US": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"],
            "Binance Global": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"],
        },
        "Commodity": {
            "Yahoo Finance": ["XAU/USD"],
        },
    }


def build_client(provider: str):
    if provider == "Coinbase":
        return CoinbaseClient()
    if provider == "Binance US":
        return BinanceUsClient()
    if provider == "Yahoo Finance":
        return YahooFinanceCommodityClient()
    return BinanceClient()


@app.get("/api/markets")
def get_markets():
    """Returns available asset classes, providers, and symbols."""
    return market_options()


@app.get("/api/market-data")
def get_market_data(
    asset_class: str = Query(..., description="e.g. Crypto or Commodity"),
    provider: str = Query(..., description="e.g. Binance Global"),
    symbol: str = Query(..., description="e.g. BTCUSDT"),
    levels: int = Query(25, ge=5, le=100),
    history_limit: int = Query(300, ge=50, le=800),
    reset: bool = Query(False, description="Reset state for this market"),
    x_api_key: str | None = Header(None)
):
    market_key = f"{asset_class}:{provider}:{symbol}"
    is_pro = x_api_key == "PRO-QUANT-KEY"
    actual_levels = levels if is_pro else min(levels, 5)
    
    if reset:
        reset_state(market_key)
        
    state = get_state(market_key)
    client = build_client(provider)

    try:
        snapshot = client.snapshot(symbol=symbol, limit=100, trade_limit=120)
        metrics, rolling_trades, known_trade_ids = calculate_metrics(
            snapshot=snapshot,
            previous_snapshot=state.previous_snapshot,
            known_trade_ids=state.known_trade_ids,
            levels=actual_levels,
            rolling_vpin_trades=state.rolling_trades,
        )
    except (MarketDataError, ValueError, KeyError) as exc:
        logger.error(f"Error fetching market data: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))

    state.previous_snapshot = snapshot
    state.rolling_trades = rolling_trades
    state.known_trade_ids = known_trade_ids
    state.history.append(metrics)
    state.history = state.history[-history_limit:]

    is_proxy_data = getattr(snapshot, "is_proxy_data", False)
    
    signal = build_institutional_signal(
        symbol=symbol,
        asset_class=asset_class,
        provider=provider,
        metrics=metrics,
        is_proxy_data=is_proxy_data,
    )

    return {
        "metrics": metrics,
        "snapshot": {
            "bids": [{"price": b.price, "quantity": b.quantity} for b in snapshot.bids[:actual_levels]],
            "asks": [{"price": a.price, "quantity": a.quantity} for a in snapshot.asks[:actual_levels]],
            "trades": [
                {
                    "trade_id": t.trade_id,
                    "price": t.price,
                    "quantity": t.quantity,
                    "side": t.side,
                    "timestamp_ms": t.timestamp_ms
                }
                for t in snapshot.trades[-30:]
            ],
            "is_proxy_data": is_proxy_data,
            "proxy_note": getattr(snapshot, "proxy_note", ""),
        },
        "history": state.history,
        "signal": signal,
    }


@app.websocket("/api/ws/market-data")
async def websocket_market_data(
    websocket: WebSocket,
    asset_class: str,
    provider: str,
    symbol: str,
    levels: int = 25,
    history_limit: int = 300,
    refresh_seconds: float = 1.0,
    x_api_key: str | None = None
):
    await websocket.accept()
    market_key = f"{asset_class}:{provider}:{symbol}"
    is_pro = x_api_key == "PRO-QUANT-KEY"
    
    actual_refresh = refresh_seconds if is_pro else max(refresh_seconds, 2.0)
    actual_levels = levels if is_pro else min(levels, 5)
    
    state = get_state(market_key)
    client = build_client(provider)
    
    logger.info(f"WebSocket connected for {market_key} (Pro: {is_pro}, Refresh: {actual_refresh}s)")
    
    try:
        while True:
            try:
                loop = asyncio.get_running_loop()
                snapshot = await loop.run_in_executor(
                    None, 
                    lambda: client.snapshot(symbol=symbol, limit=100, trade_limit=120)
                )
                
                metrics, rolling_trades, known_trade_ids = await loop.run_in_executor(
                    None,
                    lambda: calculate_metrics(
                        snapshot=snapshot,
                        previous_snapshot=state.previous_snapshot,
                        known_trade_ids=state.known_trade_ids,
                        levels=actual_levels,
                        rolling_vpin_trades=state.rolling_trades,
                    )
                )
            except Exception as exc:
                logger.error(f"WS error fetching data for {market_key}: {exc}")
                await websocket.send_json({"error": str(exc)})
                await asyncio.sleep(actual_refresh)
                continue

            state.previous_snapshot = snapshot
            state.rolling_trades = rolling_trades
            state.known_trade_ids = known_trade_ids
            state.history.append(metrics)
            state.history = state.history[-history_limit:]

            is_proxy_data = getattr(snapshot, "is_proxy_data", False)
            signal = build_institutional_signal(
                symbol=symbol,
                asset_class=asset_class,
                provider=provider,
                metrics=metrics,
                is_proxy_data=is_proxy_data,
            )
            
            signal_dict = signal.__dict__.copy()

            response_data = {
                "metrics": metrics,
                "snapshot": {
                    "bids": [{"price": b.price, "quantity": b.quantity} for b in snapshot.bids[:actual_levels]],
                    "asks": [{"price": a.price, "quantity": a.quantity} for a in snapshot.asks[:actual_levels]],
                    "trades": [
                        {
                            "trade_id": t.trade_id,
                            "price": t.price,
                            "quantity": t.quantity,
                            "side": t.side,
                            "timestamp_ms": t.timestamp_ms
                        }
                        for t in snapshot.trades[-30:]
                    ],
                    "is_proxy_data": is_proxy_data,
                    "proxy_note": getattr(snapshot, "proxy_note", ""),
                },
                "history": state.history,
                "signal": signal_dict,
            }
            
            await websocket.send_json(jsonable_encoder(response_data))
            await asyncio.sleep(actual_refresh)
            
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected for {market_key}")


@app.get("/api/export")
def export_history(
    asset_class: str = Query(...),
    provider: str = Query(...),
    symbol: str = Query(...),
    x_api_key: str | None = Header(None)
):
    if x_api_key != "PRO-QUANT-KEY":
        raise HTTPException(status_code=403, detail="PRO subscription required for CSV export.")
    
    market_key = f"{asset_class}:{provider}:{symbol}"
    state = get_state(market_key)
    
    output = io.StringIO()
    if state.history:
        writer = csv.DictWriter(output, fieldnames=state.history[0].__dict__.keys())
        writer.writeheader()
        for item in state.history:
            writer.writerow(item.__dict__)
            
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]), 
        media_type="text/csv", 
        headers={"Content-Disposition": f"attachment; filename={symbol}_microstructure.csv"}
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
