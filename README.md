# Quant-Q · Market Microstructure Terminal

A private dashboard for real-time **market microstructure** analysis: depth of market (L2), spread, LOB imbalance, VPIN, and institutional signals for crypto and commodities.

The FastAPI backend pulls data from exchanges (Binance, Coinbase) with automatic fallback to Yahoo Finance. The React frontend displays live metrics over WebSocket.

---

## Features

- **Multi-market** — Crypto (Binance Global, Binance US, Coinbase) and Commodity (Yahoo Finance / XAU-USD)
- **Live stream** — Automatic updates via WebSocket (`/api/ws/market-data`)
- **Depth of Market (L2)** — Bid/ask ladder with depth visualization
- **Microstructure metrics** — Spread (bps), LOB imbalance, VPIN, order-to-trade ratio, market resilience
- **Engine signal** — Risk classification: `NORMAL`, `WATCH`, `HIGH MICROSTRUCTURE RISK`
- **Institutional output (Pro)** — BUY/SELL/NEUTRAL, entry zone, targets, invalidation, execution trigger, catalysts
- **CSV export (Pro)** — Download metric history as CSV
- **Data fallback** — If exchange APIs are blocked, automatically uses Yahoo Finance proxy (synthetic OHLC/volume)

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| Backend | Python 3.11+, FastAPI, Uvicorn, NumPy, Pandas, yfinance |
| Frontend | React 18, TypeScript, Vite, Recharts, Lucide React |
| Dev | `concurrently` (via `npx`) to run backend + frontend together |

---

## Prerequisites

- **Python** ≥ 3.11
- **Node.js** ≥ 18 (LTS recommended)
- **npm**
- **Internet connection** — required for live market data

---

## Installation

```bash
git clone https://github.com/Taufan-7710/Micro-structure-terminal.git
cd Micro-structure-terminal
```

### Backend

```bash
cd backend
pip install .
cd ..
```

Or with a virtual environment (recommended):

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install ./backend
```

### Frontend

```bash
cd frontend
npm install
cd ..
```

---

## Running the App

### Option 1 — Backend + frontend together (recommended)

From the project root:

```bash
npm start
```

| Service | URL |
|---------|-----|
| Backend API | http://localhost:8000 |
| Frontend (Vite) | http://localhost:5173 |
| API docs (Swagger) | http://localhost:8000/docs |

Open your browser at **http://localhost:5173**.

### Option 2 — Run separately

**Terminal 1 — Backend:**

```bash
cd backend
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

**Terminal 2 — Frontend:**

```bash
cd frontend
npm run dev
```

### Build frontend (production)

```bash
cd frontend
npm run build
npm run preview
```

---

## Project Structure

```
Micro-structure-terminal/
├── backend/
│   ├── main.py                          # FastAPI app, REST + WebSocket
│   ├── pyproject.toml                   # Python dependencies
│   └── market_microstructure/
│       ├── binance.py                   # Binance, Coinbase, Yahoo Finance clients
│       └── metrics.py                   # Metric calculations & institutional signals
├── frontend/
│   ├── src/
│   │   ├── App.tsx                      # Main dashboard UI
│   │   ├── main.tsx                     # React entry point
│   │   └── index.css                    # Terminal styling
│   ├── package.json
│   └── vite.config.ts
├── package.json                         # `npm start` script
└── .gitignore
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/markets` | List asset classes, providers, and symbols |
| `GET` | `/api/market-data` | Metric snapshot + order book (REST) |
| `WS` | `/api/ws/market-data` | Live metric stream |
| `GET` | `/api/export` | Export history as CSV (Pro) |

### REST example

```
GET http://localhost:8000/api/market-data?asset_class=Crypto&provider=Binance%20Global&symbol=BTCUSDT&levels=15
```

### WebSocket example

```
ws://localhost:8000/api/ws/market-data?asset_class=Crypto&provider=Binance%20Global&symbol=BTCUSDT&levels=15&refresh_seconds=3
```

---

## Free vs Pro Tier

| Feature | Free | Pro |
|---------|------|-----|
| Mid price, spread, LOB, VPIN | ✅ | ✅ |
| Engine signal (NORMAL/WATCH/RISK) | ✅ | ✅ |
| Depth levels | Max 5 | Up to 100 (configurable) |
| Refresh interval | Min 2 seconds | Down to 1 second |
| Institutional signals (BUY/SELL, TP, etc.) | ❌ | ✅ |
| CSV export | ❌ | ✅ |

**Pro API key (demo):** `PRO-QUANT-KEY`

Enter the key in the frontend sidebar, then click **Unlock** or press Enter. The key is stored in browser `localStorage`.

For REST/WS requests, send the header or query parameter:

```
x-api-key: PRO-QUANT-KEY
```

---

## Environment Variables (Backend)

| Variable | Default | Description |
|----------|---------|-------------|
| `CRYPTO_FALLBACK_TO_YFINANCE` | `true` | Fall back to Yahoo Finance when an exchange fails |
| `COINBASE_FALLBACK_TO_BINANCE` | `true` | If Coinbase fails, try Binance |
| `COINBASE_VERIFY_SSL` | `true` | Verify Coinbase SSL (`false` for corporate proxies) |

Example (Windows PowerShell):

```powershell
$env:CRYPTO_FALLBACK_TO_YFINANCE = "true"
$env:COINBASE_VERIFY_SSL = "false"
cd backend
uvicorn main:app --reload
```

---

## Data & Network Notes

- **Native exchange data** — Order book and trade tape come directly from Binance/Coinbase when APIs are reachable.
- **Proxy data** — If exchanges are blocked (firewall, geo-restriction, redirect), the backend uses Yahoo Finance. The UI shows a **Proxy Data** badge. Spread and depth are synthetic estimates — **not** real Level-2 data.
- **Commodity (XAU/USD)** — Always via Yahoo Finance (`GC=F` futures proxy).

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `Cannot reach backend at http://localhost:8000` | Make sure the backend is running on port 8000 |
| `WebSocket disconnected` | Restart the backend; check firewall/antivirus |
| Empty data / HTTP 500 | Try another provider or enable Yahoo Finance fallback |
| `pip install` fails | Ensure Python ≥ 3.11 and an up-to-date pip |
| Port 8000/5173 already in use | Change the port in uvicorn / Vite config |

---

## Disclaimer

This project is for **microstructure analysis and research**, not financial advice. Signals and metrics are indicative only. Always validate with a live broker feed before executing trades.

---

## License

Private project — [Taufan-7710/Micro-structure-terminal](https://github.com/Taufan-7710/Micro-structure-terminal).
