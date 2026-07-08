from __future__ import annotations
import dataclasses
import datetime
import numpy as np
import pandas as pd

from market_microstructure.binance import MarketSnapshot, OrderBookLevel, Trade


@dataclasses.dataclass(frozen=True)
class MicrostructureMetrics:
    timestamp: datetime.datetime
    best_bid: float
    best_ask: float
    mid_price: float
    spread: float
    spread_bps: float
    bid_depth_qty: float
    ask_depth_qty: float
    bid_depth_notional: float
    ask_depth_notional: float
    lob_imbalance: float
    vpin: float
    order_to_trade_ratio: float
    market_resilience: float
    trade_volume_qty: float
    buy_volume_qty: float
    sell_volume_qty: float
    signal: str
    bias: str


@dataclasses.dataclass(frozen=True)
class InstitutionalSignal:
    action: str            # BUY / SELL / NEUTRAL
    entry_side: str        # "BUY" | "SELL" | "WAIT"
    confidence: str        # HIGH (82/100)
    liquidity_state: str   # one-line status from live book
    institutional_read: str
    catalysts: str         # market-context catalysts
    entry_zone: str
    invalidation: str
    targets: str           # TP1, TP2, TP3 with prices
    execution_trigger: str
    risk_note: str
    copy_text: str


# ── Static macro catalysts per symbol ──────────────────────────────────────────
MACRO_CATALYSTS: dict[str, list[str]] = {
    # Crypto
    "BTCUSDT": [
        "Fed pivot narrative: market pricing rate cuts in H2 2025 (CME FedWatch >65%)",
        "Bitcoin halving (Apr 2024) supply shock — historical 12–18 month bull cycle effect",
        "Spot BTC ETF inflows: BlackRock IBIT, Fidelity FBTC accumulating $M/day",
        "Institutional adoption: MicroStrategy, Tesla, sovereign wealth funds accumulating",
    ],
    "BTC-USD": [
        "Fed pivot narrative: market pricing rate cuts in H2 2025 (CME FedWatch >65%)",
        "Bitcoin halving (Apr 2024) supply shock — historical 12–18 month bull cycle",
        "Spot ETF inflows: BlackRock IBIT sustaining daily net positive inflows",
        "On-chain: Exchange reserves near multi-year lows — supply shock thesis intact",
    ],
    "ETHUSDT": [
        "Ethereum Pectra upgrade roadmap boosting staking yield + EIP-7251",
        "Spot ETH ETF approval expectations — institutional demand catalyst",
        "L2 ecosystem (Arbitrum, Base) TVL growing, driving ETH fee burn via EIP-1559",
        "Fed rate cut expectations reduce opportunity cost vs DeFi yields",
    ],
    "ETH-USD": [
        "Ethereum Pectra upgrade roadmap boosting staking yield + EIP-7251",
        "Spot ETH ETF approval expectations — institutional demand catalyst",
        "L2 TVL growth driving ETH fee burn; EIP-1559 deflationary pressure",
    ],
    "SOLUSDT": [
        "Solana ETF filings by Franklin Templeton, VanEck — institutional catalyst",
        "DePIN and memecoin boom driving SOL network fees to record highs",
        "Firedancer client launch improving network reliability and throughput",
    ],
    "SOL-USD": [
        "Solana ETF filings by Franklin Templeton — institutional demand signal",
        "DePIN ecosystem growth (Helium, Hivemapper) driving native SOL utility",
    ],
    "XRPUSDT": [
        "Ripple SEC lawsuit partial victory — legal clarity reducing regulatory risk",
        "XRP ETF filing by Bitwise; potential approval catalyst in 2025",
        "Ripple ODL (On-Demand Liquidity) cross-border payment adoption expanding",
    ],
    "XRP-USD": [
        "Ripple SEC lawsuit partial settlement — regulatory overhang clearing",
        "XRP ETF potential approval — institutional access catalyst",
    ],
    "DOGE-USD": [
        "Elon Musk DOGE/DoGE government efficiency project — brand visibility catalyst",
        "X (Twitter) payment integration rumors — utility speculation premium",
    ],
    "BNBUSDT": [
        "Binance ecosystem growth: BNB Chain TVL expanding; token burn continuing quarterly",
        "Binance legal clarity post-DOJ settlement — regulatory overhang reduced",
    ],
    # Commodities
    "XAU/USD": [
        "Central bank gold buying at record pace (China, India, Poland) — structural demand",
        "Fed rate cut expectations: lower real yields historically bullish for gold",
        "Geopolitical risk premium: Middle East tensions, Russia-Ukraine, Taiwan Strait",
        "US dollar weakness: DXY softening supports gold's inverse correlation",
        "De-dollarization trend: global reserves diversifying away from USD into gold",
    ],
}

_GENERIC_CRYPTO_CATALYSTS = [
    "Broad crypto risk-on sentiment: BTC correlation driving altcoin beta",
    "Fed dovish pivot expectations supporting risk assets broadly",
    "Institutional crypto exposure expanding via ETFs and prime brokerage",
]

_GENERIC_COMMODITY_CATALYSTS = [
    "Global supply chain disruptions maintaining commodity price floor",
    "Central bank reserve diversification supporting hard asset demand",
]


def _get_catalysts(symbol: str, asset_class: str, action: str) -> str:
    cats = MACRO_CATALYSTS.get(symbol, None)
    if cats is None:
        cats = _GENERIC_CRYPTO_CATALYSTS if asset_class == "Crypto" else _GENERIC_COMMODITY_CATALYSTS
    # For SELL/NEUTRAL, flip the framing
    if action == "SELL":
        return "; ".join(cats[:2]) + " — however, microstructure flow showing distribution pressure."
    elif action == "NEUTRAL":
        return "; ".join(cats[:2]) + " — market awaiting confirmation, mixed flow signals."
    return "; ".join(cats[:3])


def calculate_metrics(
    snapshot: MarketSnapshot,
    previous_snapshot: MarketSnapshot | None,
    known_trade_ids: set[int],
    levels: int,
    rolling_vpin_trades: list[Trade],
) -> tuple[MicrostructureMetrics, list[Trade], set[int]]:
    if not snapshot.bids or not snapshot.asks:
        raise ValueError("Order book kosong dari exchange.")

    bids = snapshot.bids[:levels]
    asks = snapshot.asks[:levels]
    now = datetime.datetime.now(datetime.timezone.utc)
    best_bid = bids[0].price
    best_ask = asks[0].price
    mid_price = (best_bid + best_ask) / 2
    spread = best_ask - best_bid
    spread_bps = (spread / mid_price) * 10_000 if mid_price else 0
    bid_depth_qty = sum(level.quantity for level in bids)
    ask_depth_qty = sum(level.quantity for level in asks)
    bid_depth_notional = sum(level.price * level.quantity for level in bids)
    ask_depth_notional = sum(level.price * level.quantity for level in asks)
    lob_imbalance = safe_ratio(bid_depth_qty - ask_depth_qty, bid_depth_qty + ask_depth_qty)

    new_trades = [trade for trade in snapshot.trades if trade.trade_id not in known_trade_ids]
    if not new_trades:
        new_trades = snapshot.trades[-10:]
    next_known_ids = set(known_trade_ids)
    next_known_ids.update(trade.trade_id for trade in snapshot.trades)
    next_known_ids = set(sorted(next_known_ids)[-2_000:])

    vpin_window = (rolling_vpin_trades + new_trades)[-500:]
    buy_volume_qty = sum(trade.quantity for trade in vpin_window if trade.side == "buy")
    sell_volume_qty = sum(trade.quantity for trade in vpin_window if trade.side == "sell")
    trade_volume_qty = buy_volume_qty + sell_volume_qty
    vpin = abs(buy_volume_qty - sell_volume_qty) / trade_volume_qty if trade_volume_qty else 0

    quote_activity = estimate_quote_activity(previous_snapshot, snapshot, levels)
    recent_trade_volume = sum(trade.quantity for trade in new_trades)
    order_to_trade_ratio = quote_activity / recent_trade_volume if recent_trade_volume else 0
    current_depth = bid_depth_qty + ask_depth_qty
    previous_depth = depth_quantity(previous_snapshot, levels) if previous_snapshot else current_depth
    resilience_base = current_depth / previous_depth if previous_depth else 1
    market_resilience = float(np.clip(resilience_base / (1 + spread_bps / 20), 0, 1.5))
    signal = classify_signal(vpin, lob_imbalance, spread_bps, order_to_trade_ratio, market_resilience)
    bias = classify_bias(lob_imbalance, vpin, spread_bps)

    metrics = MicrostructureMetrics(
        timestamp=now,
        best_bid=best_bid,
        best_ask=best_ask,
        mid_price=mid_price,
        spread=spread,
        spread_bps=spread_bps,
        bid_depth_qty=bid_depth_qty,
        ask_depth_qty=ask_depth_qty,
        bid_depth_notional=bid_depth_notional,
        ask_depth_notional=ask_depth_notional,
        lob_imbalance=lob_imbalance,
        vpin=float(np.clip(vpin, 0, 1)),
        order_to_trade_ratio=float(order_to_trade_ratio),
        market_resilience=market_resilience,
        trade_volume_qty=trade_volume_qty,
        buy_volume_qty=buy_volume_qty,
        sell_volume_qty=sell_volume_qty,
        signal=signal,
        bias=bias,
    )
    return metrics, vpin_window, next_known_ids


def build_institutional_signal(
    symbol: str,
    asset_class: str,
    provider: str,
    metrics: MicrostructureMetrics,
    is_proxy_data: bool,
) -> InstitutionalSignal:
    action = decide_action(metrics)        # BUY | SELL | NEUTRAL
    entry_side = action                    # same as action
    liquidity_state = describe_liquidity(metrics)
    institutional_read = describe_institutional_read(metrics)
    confidence = confidence_score(action, metrics)
    catalysts = _get_catalysts(symbol, asset_class, action)

    # ── Dynamic price levels ────────────────────────────────────────────────────
    atr_proxy = max(metrics.spread * 8, metrics.mid_price * (0.004 if is_proxy_data else 0.0018))
    p = metrics.mid_price

    if action == "BUY":
        entry_zone = f"{metrics.best_bid:,.4f} – {metrics.mid_price:,.4f}"
        invalidation = (
            f"Harga tutup/hold di bawah {p - atr_proxy:,.4f} "
            f"(={atr_proxy / p * 100:.2f}% dari mid). "
            f"LOB imbalance flip ke negatif, atau VPIN melonjak di atas 0.80."
        )
        tp1 = p + atr_proxy * 1.5
        tp2 = p + atr_proxy * 2.8
        tp3 = p + atr_proxy * 4.5
        targets = (
            f"TP1 {tp1:,.4f} (+{atr_proxy * 1.5 / p * 100:.2f}%) | "
            f"TP2 {tp2:,.4f} (+{atr_proxy * 2.8 / p * 100:.2f}%) | "
            f"TP3 {tp3:,.4f} (+{atr_proxy * 4.5 / p * 100:.2f}%)"
        )
        execution_trigger = (
            f"Entry BUY saat: (1) harga reclaim dan hold di atas mid {p:,.4f}, "
            f"(2) LOB imbalance ≥ +0.28 pada dua snapshot berturut-turut, "
            f"(3) spread ≤ {metrics.spread_bps * 1.4:.2f} bps, "
            f"(4) VPIN ≤ 0.70. "
            f"Konfirmasi dengan volume buy > sell pada tick terakhir."
        )

    elif action == "SELL":
        entry_zone = f"{metrics.mid_price:,.4f} – {metrics.best_ask:,.4f}"
        invalidation = (
            f"Harga tutup/hold di atas {p + atr_proxy:,.4f} "
            f"(={atr_proxy / p * 100:.2f}% dari mid). "
            f"LOB imbalance kembali positif, atau bid-side depth membalik dominan."
        )
        tp1 = p - atr_proxy * 1.5
        tp2 = p - atr_proxy * 2.8
        tp3 = p - atr_proxy * 4.5
        targets = (
            f"TP1 {tp1:,.4f} (-{atr_proxy * 1.5 / p * 100:.2f}%) | "
            f"TP2 {tp2:,.4f} (-{atr_proxy * 2.8 / p * 100:.2f}%) | "
            f"TP3 {tp3:,.4f} (-{atr_proxy * 4.5 / p * 100:.2f}%)"
        )
        execution_trigger = (
            f"Entry SELL saat: (1) harga reject dan hold di bawah mid {p:,.4f}, "
            f"(2) LOB imbalance ≤ -0.28 pada dua snapshot berturut-turut, "
            f"(3) spread ≤ {metrics.spread_bps * 1.4:.2f} bps, "
            f"(4) VPIN ≤ 0.70. "
            f"Konfirmasi dengan volume sell > buy pada tick terakhir."
        )

    else:  # NEUTRAL
        entry_zone = f"Accumulation zone: {p - atr_proxy * 0.5:,.4f} – {p + atr_proxy * 0.5:,.4f}"
        invalidation = (
            f"Jangan entry paksa. Tunggu LOB imbalance tembus ±0.30 secara konsisten "
            f"atau VPIN turun ke bawah 0.50 dengan spread stabil ≤ {metrics.spread_bps:.2f} bps."
        )
        tp1 = p + atr_proxy * 1.2
        tp2 = p + atr_proxy * 2.2
        targets = (
            f"Jika BUY terkonfirmasi: TP1 {tp1:,.4f} | TP2 {tp2:,.4f}. "
            f"Jika SELL terkonfirmasi: TP1 {(p - atr_proxy * 1.2):,.4f} | TP2 {(p - atr_proxy * 2.2):,.4f}."
        )
        execution_trigger = (
            f"Pantau: LOB imbalance ≥ +0.30 → setup BUY. LOB imbalance ≤ -0.30 → setup SELL. "
            f"VPIN harus ≤ 0.65 dan spread ≤ {max(metrics.spread_bps * 1.3, 3.5):.2f} bps sebelum entry. "
            f"Jangan eksekusi saat liquidity stagnan (market resilience < 0.60)."
        )

    if is_proxy_data:
        risk_note = (
            "Data dari Yahoo Finance adalah OHLC/volume proxy, bukan full Level-2 order book. "
            "Spread dan depth bersifat estimasi sintetis. Wajib konfirmasi dengan live broker feed "
            "(e.g., OANDA, Interactive Brokers) sebelum eksekusi. Bukan financial advice."
        )
    else:
        risk_note = (
            "Gunakan position sizing ≤2% per trade. Pasang stop-loss di harga invalidation. "
            "Signal microstructure bersifat short-term (menit–jam). Validasi ulang di TF higher (4H/1D) "
            "dan konfirmasi dengan volume data exchange sebelum eksekusi. Bukan financial advice."
        )

    copy_text = "\n".join([
        f"QUANT-Q MICROSTRUCTURE SIGNAL | {symbol} | {asset_class} | {provider}",
        f"Action: {action} | Confidence: {confidence}",
        f"Liquidity State: {liquidity_state}",
        f"Catalysts: {catalysts}",
        f"Institutional Read: {institutional_read}",
        f"Mid: {metrics.mid_price:,.4f} | Spread: {metrics.spread_bps:.2f} bps | VPIN: {metrics.vpin:.3f} | LOB: {metrics.lob_imbalance:.3f}",
        f"Entry Zone: {entry_zone}",
        f"Targets: {targets}",
        f"Invalidation: {invalidation}",
        f"Execution Trigger: {execution_trigger}",
        f"Risk Note: {risk_note}",
    ])

    return InstitutionalSignal(
        action=action,
        entry_side=entry_side,
        confidence=confidence,
        liquidity_state=liquidity_state,
        institutional_read=institutional_read,
        catalysts=catalysts,
        entry_zone=entry_zone,
        invalidation=invalidation,
        targets=targets,
        execution_trigger=execution_trigger,
        risk_note=risk_note,
        copy_text=copy_text,
    )


def decide_action(metrics: MicrostructureMetrics) -> str:
    """BUY | SELL | NEUTRAL — no hidden tiers."""
    toxic_flow = metrics.vpin >= 0.82
    unstable = metrics.spread_bps >= 10 or metrics.market_resilience < 0.45
    quote_noise = metrics.order_to_trade_ratio >= 40
    if toxic_flow or unstable or quote_noise:
        return "NEUTRAL"
    if metrics.lob_imbalance >= 0.28 and metrics.vpin < 0.78 and metrics.spread_bps < 8:
        return "BUY"
    if metrics.lob_imbalance <= -0.28 and metrics.vpin < 0.78 and metrics.spread_bps < 8:
        return "SELL"
    return "NEUTRAL"


def describe_liquidity(metrics: MicrostructureMetrics) -> str:
    """Derives liquidity state entirely from live book data."""
    spread_ok = metrics.spread_bps <= 4
    resilience_ok = metrics.market_resilience >= 0.75
    spread_stressed = metrics.spread_bps >= 10
    resilience_stressed = metrics.market_resilience < 0.45

    bid_dom = metrics.lob_imbalance >= 0.30
    ask_dom = metrics.lob_imbalance <= -0.30

    if spread_stressed or resilience_stressed:
        return "STRESSED — MM widening spread, thin book depth"
    if spread_ok and resilience_ok:
        if bid_dom:
            return "HEALTHY / BID-DOMINANT — tight spread, bid depth absorbing sells"
        if ask_dom:
            return "HEALTHY / ASK-DOMINANT — tight spread, ask depth capping rallies"
        return "HEALTHY / BALANCED — tight spread, book depth resilient"
    if bid_dom:
        return "MIXED / BID-SIDE PRESSURE — accumulation likely, confirm with VPIN"
    if ask_dom:
        return "MIXED / ASK-SIDE PRESSURE — distribution likely, confirm with VPIN"
    return "MIXED — no clear directional liquidity dominance"


def describe_institutional_read(metrics: MicrostructureMetrics) -> str:
    notes = []
    # LOB bias
    if metrics.lob_imbalance >= 0.45:
        notes.append("strong bid-side absorption; smart money accumulating aggressively")
    elif metrics.lob_imbalance >= 0.28:
        notes.append("bid-side liquidity dominant; early accumulation signal")
    elif metrics.lob_imbalance <= -0.45:
        notes.append("heavy ask-side pressure; institutional distribution in progress")
    elif metrics.lob_imbalance <= -0.28:
        notes.append("ask-side dominant; sell-side interest elevated")
    else:
        notes.append("liquidity balanced; no clear institutional directional bias")
    # VPIN
    if metrics.vpin >= 0.80:
        notes.append("VPIN critically high — informed toxic flow; high adverse selection risk")
    elif metrics.vpin >= 0.65:
        notes.append("VPIN elevated — informed flow increasing; caution on entry timing")
    elif metrics.vpin <= 0.30:
        notes.append("VPIN low — clean uninformed flow; favorable for entry")
    # OTT
    if metrics.order_to_trade_ratio >= 30:
        notes.append("OTT ratio high — likely spoofing/layering activity; fake liquidity risk")
    elif metrics.order_to_trade_ratio >= 15:
        notes.append("OTT elevated — monitor for quote stuffing")
    # Resilience
    if metrics.market_resilience >= 0.95:
        notes.append("market resilience strong — liquidity replenishes quickly post-impact")
    elif metrics.market_resilience < 0.50:
        notes.append("low resilience — liquidity fragile; large orders will move price significantly")
    return "; ".join(notes)


def confidence_score(action: str, metrics: MicrostructureMetrics) -> str:
    if action == "NEUTRAL":
        score = max(20, int(40 - abs(metrics.lob_imbalance) * 20))
        return f"LOW ({score}/100) — no clean directional setup"
    
    score = 45
    score += min(abs(metrics.lob_imbalance) * 80, 28)
    score += 12 if 0.25 <= metrics.vpin <= 0.65 else -10
    score += 10 if metrics.spread_bps <= 3.5 else (5 if metrics.spread_bps <= 6 else 0)
    score += 8 if metrics.market_resilience >= 0.80 else (-8 if metrics.market_resilience < 0.55 else 0)
    score -= 15 if metrics.order_to_trade_ratio >= 25 else 0
    bounded = int(np.clip(score, 0, 96))
    label = "HIGH" if bounded >= 75 else ("MEDIUM" if bounded >= 55 else "LOW")
    return f"{label} ({bounded}/100)"


def order_book_frame(levels: list[OrderBookLevel], side: str) -> pd.DataFrame:
    frame = pd.DataFrame(
        [{"side": side, "price": level.price, "quantity": level.quantity,
          "notional": level.price * level.quantity} for level in levels]
    )
    if frame.empty:
        return pd.DataFrame(columns=["side", "price", "quantity", "notional", "cumulative_quantity"])
    frame["cumulative_quantity"] = frame["quantity"].cumsum()
    return frame


def history_frame(history: list[MicrostructureMetrics]) -> pd.DataFrame:
    return pd.DataFrame([item.__dict__ for item in history])


def trades_frame(trades: list[Trade]) -> pd.DataFrame:
    rows = [
        {
            "time": datetime.datetime.fromtimestamp(trade.timestamp_ms / 1000, tz=datetime.timezone.utc),
            "side": trade.side,
            "price": trade.price,
            "quantity": trade.quantity,
            "notional": trade.price * trade.quantity,
        }
        for trade in trades
    ]
    return pd.DataFrame(rows)


def estimate_quote_activity(
    previous_snapshot: MarketSnapshot | None,
    snapshot: MarketSnapshot,
    levels: int,
) -> float:
    if previous_snapshot is None:
        return 0
    previous_book = level_map(previous_snapshot.bids[:levels]) | {
        -price: qty for price, qty in level_map(previous_snapshot.asks[:levels]).items()
    }
    current_book = level_map(snapshot.bids[:levels]) | {
        -price: qty for price, qty in level_map(snapshot.asks[:levels]).items()
    }
    all_prices = set(previous_book) | set(current_book)
    return sum(abs(current_book.get(price, 0) - previous_book.get(price, 0)) for price in all_prices)


def level_map(levels: list[OrderBookLevel]) -> dict[float, float]:
    return {level.price: level.quantity for level in levels}


def depth_quantity(snapshot: MarketSnapshot | None, levels: int) -> float:
    if snapshot is None:
        return 0
    return sum(level.quantity for level in snapshot.bids[:levels] + snapshot.asks[:levels])


def safe_ratio(numerator: float, denominator: float) -> float:
    if denominator == 0:
        return 0 
    return numerator / denominator


def classify_signal(
    vpin: float,
    lob_imbalance: float,
    spread_bps: float,
    order_to_trade_ratio: float,
    market_resilience: float,
) -> str:
    risk_score = 0
    if vpin >= 0.7:   risk_score += 2
    elif vpin >= 0.55: risk_score += 1
    if abs(lob_imbalance) >= 0.45: risk_score += 2
    elif abs(lob_imbalance) >= 0.3: risk_score += 1
    if spread_bps >= 8:   risk_score += 2
    elif spread_bps >= 4:  risk_score += 1
    if order_to_trade_ratio >= 30: risk_score += 2
    elif order_to_trade_ratio >= 12: risk_score += 1
    if market_resilience < 0.6: risk_score += 1
    if risk_score >= 5: return "HIGH MICROSTRUCTURE RISK"
    if risk_score >= 3: return "WATCH"
    return "NORMAL"


def classify_bias(lob_imbalance: float, vpin: float, spread_bps: float) -> str:
    if spread_bps > 10 or vpin > 0.8:
        return "NO TRADE / WAIT"
    if lob_imbalance >= 0.28:
        return "BULLISH BIAS"
    if lob_imbalance <= -0.28:
        return "BEARISH BIAS"
    return "NEUTRAL"