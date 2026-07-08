import { useState, useEffect, useCallback, useRef, KeyboardEvent } from 'react';
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, AreaChart, Area, ReferenceLine,
} from 'recharts';
import { Activity, RefreshCcw, AlertTriangle, Download, Zap, Lock, Unlock, CheckCircle } from 'lucide-react';
import './index.css';

/* ── Types ── */
interface MarketOptions { [ac: string]: { [prov: string]: string[] } }
interface OBLevel { price: number; quantity: number }
interface Snapshot {
  bids: OBLevel[]; asks: OBLevel[]
  is_proxy_data: boolean; proxy_note: string
}
interface Metrics {
  timestamp: string; best_bid: number; best_ask: number; mid_price: number
  spread: number; spread_bps: number; lob_imbalance: number
  vpin: number; order_to_trade_ratio: number; market_resilience: number; bias: string
}
interface Signal {
  action: string;        // BUY | SELL | NEUTRAL
  entry_side: string;
  confidence: string;
  liquidity_state: string
  institutional_read: string;
  catalysts: string;
  entry_zone: string;
  invalidation: string;
  targets: string;
  execution_trigger: string;
  risk_note: string;
  copy_text: string
}
interface MarketData { metrics: Metrics; snapshot: Snapshot; history: Metrics[]; signal: Signal }

/* ── Helpers ── */
const fmt = (n: number | null | undefined, d = 4) =>
  n == null ? '—' : new Intl.NumberFormat('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }).format(n);

// Compact number for OB cells: max 2 decimal for price, 4 for qty
const fmtP = (n: number) => new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);
const fmtQ = (n: number) => {
  if (n >= 1000) return new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 }).format(n);
  if (n >= 1)    return new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);
  return new Intl.NumberFormat('en-US', { minimumFractionDigits: 4, maximumFractionDigits: 4 }).format(n);
};

const fmtT = (iso: string) => {
  try { return new Date(iso).toLocaleTimeString('en-US', { hour12: false }); } catch { return iso; }
};

/* ── Animated value ── */
function AVal({ v, cls }: { v: string; cls?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const prev = useRef(v);
  useEffect(() => {
    if (prev.current !== v && ref.current) {
      ref.current.classList.remove('val-flash');
      void ref.current.offsetWidth;
      ref.current.classList.add('val-flash');
      prev.current = v;
    }
  }, [v]);
  return <span ref={ref} className={`mc-value mono ${cls ?? ''}`}>{v}</span>;
}

/* ── Tooltip style ── */
const ttStyle = {
  backgroundColor: 'var(--bg-panel)',
  borderColor: 'var(--border)',
  borderRadius: 10,
  color: 'var(--text-primary)',
  fontSize: '0.72rem',
  boxShadow: '0 8px 32px rgba(0,0,0,0.5)',
};

/* ════════════════════════════════════════════ APP ════════════════════════════════════════════ */
export default function App() {
  const [markets,  setMarkets]  = useState<MarketOptions>({});
  const [ac,       setAc]       = useState('');
  const [prov,     setProv]     = useState('');
  const [sym,      setSym]      = useState('');
  const [levels,   setLevels]   = useState(15);
  const [refreshInterval, setRefreshInterval] = useState(3);
  const [live,     setLive]     = useState(true);

  // apiKey = committed key used in all requests
  // apiKeyDraft = value currently typed in input (not yet applied)
  const [apiKey,      setApiKey]      = useState(() => localStorage.getItem('quant_api_key') || '');
  const [apiKeyDraft, setApiKeyDraft] = useState(() => localStorage.getItem('quant_api_key') || '');
  const isPro = apiKey === 'PRO-QUANT-KEY';

  const [data,    setData]    = useState<MarketData | null>(null);
  const [error,   setError]   = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [now,     setNow]     = useState(new Date());

  const lastKey = useRef('');

  const commitApiKey = () => {
    setApiKey(apiKeyDraft);
    localStorage.setItem('quant_api_key', apiKeyDraft);
  };

  const handleApiKeyKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') commitApiKey();
  };

  /* Clock */
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(t); }, []);

  /* Load markets */
  useEffect(() => {
    fetch('http://localhost:8000/api/markets')
      .then(r => r.json())
      .then((d: MarketOptions) => {
        setMarkets(d);
        const a = Object.keys(d)[0];
        if (!a) return;
        setAc(a);
        const p = Object.keys(d[a])[0];
        setProv(p);
        setSym(d[a][p][0]);
      })
      .catch(() => setError('Cannot reach backend at http://localhost:8000'));
  }, []);

  /* Cascade selects */
  useEffect(() => {
    if (ac && markets[ac] && !markets[ac][prov]) {
      const p = Object.keys(markets[ac])[0];
      setProv(p);
      setSym(markets[ac][p][0]);
    }
  }, [ac]);

  useEffect(() => {
    if (ac && prov && markets[ac]?.[prov] && !markets[ac][prov].includes(sym))
      setSym(markets[ac][prov][0]);
  }, [prov]);

  /* Fetch (REST) */
  const fetchData = useCallback(async (reset = false) => {
    if (!ac || !prov || !sym) return;
    setLoading(true);
    const key = `${ac}:${prov}:${sym}`;
    try {
      const url = new URL('http://localhost:8000/api/market-data');
      url.searchParams.append('asset_class', ac);
      url.searchParams.append('provider', prov);
      url.searchParams.append('symbol', sym);
      url.searchParams.append('levels', levels.toString());
      if (reset || lastKey.current !== key) url.searchParams.append('reset', 'true');
      const res = await fetch(url.toString(), { headers: apiKey ? { 'x-api-key': apiKey } : {} });
      if (!res.ok) throw new Error((await res.json()).detail || 'Fetch failed');
      setData(await res.json()); setError(null); lastKey.current = key;
    } catch (e: any) { setError(e.message); } finally { setLoading(false); }
  }, [ac, prov, sym, levels, apiKey]);

  /* WebSocket */
  useEffect(() => {
    if (!ac || !prov || !sym) return;
    if (!live) { fetchData(); return; }
    setLoading(true);
    const ws = new WebSocket(
      `ws://localhost:8000/api/ws/market-data?asset_class=${ac}&provider=${prov}&symbol=${sym}&levels=${levels}&refresh_seconds=${refreshInterval}${apiKey ? `&x_api_key=${apiKey}` : ''}`
    );
    ws.onmessage = e => {
      try {
        const r = JSON.parse(e.data);
        if (r.error) setError(`WS: ${r.error}`);
        else { setData(r); setError(null); }
      } catch { /* ignore */ } finally { setLoading(false); }
    };
    ws.onerror = () => { setError('WebSocket disconnected.'); setLoading(false); };
    return () => ws.close();
  }, [ac, prov, sym, levels, refreshInterval, apiKey, live]);

  /* Download CSV */
  const downloadCSV = async () => {
    try {
      const url = new URL('http://localhost:8000/api/export');
      ['asset_class', 'provider', 'symbol'].forEach((k, i) =>
        url.searchParams.append(k, [ac, prov, sym][i]));
      const res = await fetch(url.toString(), { headers: apiKey ? { 'x-api-key': apiKey } : {} });
      if (!res.ok) throw new Error((await res.json()).detail);
      const a = document.createElement('a');
      a.href = URL.createObjectURL(await res.blob());
      a.download = `${sym}_microstructure.csv`;
      a.click();
    } catch (e: any) { alert(`Export failed: ${e.message}`); }
  };

  /* ── Loading / error gates ── */
  if (!ac) {
    if (error) return (
      <div className="terminal-wrapper full-center">
        <div className="error-bar" style={{ maxWidth: 440 }}>
          <AlertTriangle size={18} className="eb-icon" />
          <div><div className="eb-title">Backend Unreachable</div><div className="eb-msg">{error}</div></div>
        </div>
      </div>
    );
    return (
      <div className="terminal-wrapper full-center">
        <div className="spinner" />
        <span>Connecting to backend…</span>
      </div>
    );
  }

  const m   = data?.metrics;
  const s   = data?.snapshot;
  const sig = data?.signal;
  const hist = data?.history ?? [];

  /* OB max cumulative for depth bars */
  const maxCumAsk = s ? s.asks.reduce((sum, a) => sum + a.quantity, 0) : 0;
  const maxCumBid = s ? s.bids.reduce((sum, b) => sum + b.quantity, 0) : 0;

  /* ══════════════════════════════════ RENDER ══════════════════════════════════ */
  return (
    <div className="terminal-wrapper">

      {/* ─── TOPBAR ─── */}
      <header className="terminal-header">
        <div className="terminal-logo-section">
          <Activity size={14} color="var(--accent-bright)" className="animate-pulse" />
          <span className="terminal-logo">QUANT-Q</span>
          <span className="terminal-title">Market Microstructure Terminal</span>
        </div>

        <div className="terminal-cmd">
          <div className="cmd-box">
            <span className="cmd-cursor">&gt;</span>
            <input className="cmd-input" readOnly
              value={`${ac.toUpperCase()} · ${sym.toUpperCase()} · Microstructure Analytics`} />
          </div>
        </div>

        <div className="topbar-right">
          <span className="live-label"><span className="live-dot" />LIVE</span>
          <span className="status-time">{now.toLocaleTimeString('en-US', { hour12: false })}</span>
          {loading && <RefreshCcw size={12} className="animate-spin" style={{ color: 'var(--text-muted)' }} />}
        </div>
      </header>

      <div className="app-container">

        {/* ─── SIDEBAR ─── */}
        <aside className="sidebar">
          <div className="sidebar-hd"><h2>Terminal Settings</h2></div>
          <div className="sidebar-body">

            <div className="fg">
              <label>Asset Class</label>
              <select value={ac} onChange={e => setAc(e.target.value)}>
                {Object.keys(markets).map(k => <option key={k}>{k}</option>)}
              </select>
            </div>

            <div className="fg">
              <label>Provider</label>
              <select value={prov} onChange={e => setProv(e.target.value)}>
                {markets[ac] && Object.keys(markets[ac]).map(k => <option key={k}>{k}</option>)}
              </select>
            </div>

            <div className="fg">
              <label>Symbol</label>
              <select value={sym} onChange={e => setSym(e.target.value)}>
                {markets[ac]?.[prov]?.map(k => <option key={k}>{k}</option>)}
              </select>
            </div>

            <div className="fg">
              <label>Depth Levels: {levels}</label>
              <input type="range" min="5" max="30" step="5" value={levels}
                onChange={e => setLevels(+e.target.value)} />
            </div>

            <div className="fg">
              <label>Refresh: {refreshInterval}s</label>
              <input type="range" min="1" max="10" value={refreshInterval}
                onChange={e => setRefreshInterval(+e.target.value)} />
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '.5rem' }}>
              <input type="checkbox" id="liveMode" checked={live}
                onChange={e => setLive(e.target.checked)} />
              <label htmlFor="liveMode"
                style={{ cursor: 'pointer', fontSize: '.78rem', color: 'var(--text-secondary)', margin: 0 }}>
                Live Stream
              </label>
              {live && <Zap size={11} style={{ color: 'var(--success)', marginLeft: 'auto' }} />}
            </div>

            <button className="btn btn-sidebar" onClick={() => fetchData(true)}>
              <RefreshCcw size={12} /> Reset Engine
            </button>

            <div className="pro-section">
              <div className={`pro-badge ${isPro ? 'pro-badge-active' : ''}`}>
                {isPro ? <Unlock size={9} /> : <Lock size={9} />}
                {isPro ? 'PRO — Unlocked' : 'Pro Access'}
              </div>

              {isPro ? (
                <div className="pro-status-ok">
                  <CheckCircle size={13} />
                  <span>Institutional signals active. Full depth enabled.</span>
                </div>
              ) : (
                <>
                  <div className="fg">
                    <label>API Key</label>
                    <div className="api-key-row">
                      <input
                        type="password"
                        placeholder="Enter API Key…"
                        value={apiKeyDraft}
                        onChange={e => setApiKeyDraft(e.target.value)}
                        onKeyDown={handleApiKeyKeyDown}
                        className="api-key-input"
                      />
                      <button className="btn btn-unlock" onClick={commitApiKey}>
                        Unlock
                      </button>
                    </div>
                    <span className="pro-hint">Press Enter or click Unlock to apply.</span>
                  </div>
                </>
              )}

              {isPro && (
                <button
                  className="btn btn-sidebar"
                  style={{ marginTop: '.25rem', fontSize: '.7rem', opacity: 0.6 }}
                  onClick={() => { setApiKey(''); setApiKeyDraft(''); localStorage.removeItem('quant_api_key'); }}
                >
                  Revoke Key
                </button>
              )}
            </div>
          </div>
        </aside>

        {/* ─── MAIN ─── */}
        <main className="main-content">

          {/* Page header */}
          <div className="page-header">
            <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: '.4rem' }}>
              <span className="page-title">{sym} <span>/ {prov}</span></span>
              {s?.is_proxy_data && <span className="proxy-badge">Proxy Data</span>}
            </div>
            <button className="btn btn-ghost" onClick={downloadCSV}>
              <Download size={12} /> Export CSV
            </button>
          </div>

          {/* Error bar */}
          {error && (
            <div className="error-bar">
              <AlertTriangle size={16} className="eb-icon" />
              <div><div className="eb-title">Engine Error</div><div className="eb-msg">{error}</div></div>
            </div>
          )}

          {m && (
            <>
              {/* ── Row 1: Metric cards ── */}
              <div className="metrics-row">
                {[
                  { label: 'Mid Price',     val: fmt(m.mid_price, 2) },
                  { label: 'Spread',        val: fmt(m.spread, 4),    sub: `${fmt(m.spread_bps, 2)} bps` },
                  { label: 'LOB Imbalance', val: fmt(m.lob_imbalance, 3),
                    cls: m.lob_imbalance > 0.2 ? 'text-success' : m.lob_imbalance < -0.2 ? 'text-danger' : '' },
                  { label: 'VPIN',          val: fmt(m.vpin, 3),
                    cls: m.vpin >= 0.7 ? 'text-danger' : '' },
                ].map((c, i) => (
                  <div key={c.label} className="metric-card" style={{ animationDelay: `${i * 0.055}s` }}>
                    <span className="mc-label">{c.label}</span>
                    <AVal v={c.val} cls={c.cls} />
                    {c.sub && <span className="mc-sub">{c.sub}</span>}
                  </div>
                ))}

                <div className={`signal-card signal-${sig?.action || 'NEUTRAL'}`} style={{ animationDelay: '0.22s' }}>
                  <span className="sc-label">Engine Signal</span>
                  <span className="sc-val">{sig?.action || '—'}</span>
                  <span style={{ fontSize: '.6rem', color: 'var(--text-muted)', marginTop: '.15rem', fontFamily: 'var(--font-mono)' }}>
                    {sig?.entry_side && sig.action !== 'NEUTRAL' ? `ENTRY: ${sig.entry_side}` : 'NO ENTRY'}
                  </span>
                </div>
              </div>

              {/* ── Row 2: 4 panels (DOM | Price | Spread | Flow) ── */}
              <div className="row2-grid">

                {/* Panel 1: DOM — Bid + Ask horizontal */}
                <div className="panel" style={{ animationDelay: '0.1s' }}>
                  <div className="panel-hd">
                    <span>Depth of Market (L2)</span>
                    {loading && <RefreshCcw size={11} className="animate-spin" />}
                  </div>
                  <div className="dom-inner">
                    <div className="dom-side">
                      <div className="dom-side-label ask">▲ Asks</div>
                      <div className="ob-col-hd"><span>Price</span><span className="right">Qty</span></div>
                      {s?.asks && [...s.asks].reverse().map((a, i) => {
                        const cumul = s!.asks.slice(0, s!.asks.length - i).reduce((t, x) => t + x.quantity, 0);
                        const pct   = maxCumAsk > 0 ? (cumul / maxCumAsk) * 100 : 0;
                        return (
                          <div key={i} className="ob-row" style={{ color: 'var(--danger)' }}>
                            <div className="ob-bar ob-bar-ask" style={{ width: `${pct}%` }} />
                            <span className="ob-cell">{fmtP(a.price)}</span>
                            <span className="ob-cell right">{fmtQ(a.quantity)}</span>
                          </div>
                        );
                      })}
                      <div className="ob-spread-row">SPR {fmt(m.spread, 2)}</div>
                    </div>
                    <div className="dom-divider" />
                    <div className="dom-side">
                      <div className="dom-side-label bid">▼ Bids</div>
                      <div className="ob-col-hd"><span>Price</span><span className="right">Qty</span></div>
                      {s?.bids && s.bids.map((b, i) => {
                        const cumul = s!.bids.slice(0, i + 1).reduce((t, x) => t + x.quantity, 0);
                        const pct   = maxCumBid > 0 ? (cumul / maxCumBid) * 100 : 0;
                        return (
                          <div key={i} className="ob-row" style={{ color: 'var(--success)' }}>
                            <div className="ob-bar ob-bar-bid" style={{ width: `${pct}%` }} />
                            <span className="ob-cell">{fmtP(b.price)}</span>
                            <span className="ob-cell right">{fmtQ(b.quantity)}</span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </div>

                {/* Panel 2: Price Action */}
                <div className="panel" style={{ animationDelay: '0.15s' }}>
                  <div className="panel-hd">Price Action</div>
                  <div style={{ height: 220 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={hist}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
                        <XAxis dataKey="timestamp" tickFormatter={fmtT} stroke="var(--text-muted)" fontSize={9} tickMargin={5} />
                        <YAxis domain={['auto','auto']} stroke="var(--text-muted)" fontSize={9} width={55} tickMargin={5} />
                        <Tooltip contentStyle={ttStyle} labelFormatter={fmtT} />
                        <Line type="stepAfter" dataKey="best_ask" stroke="var(--danger)"       dot={false} strokeWidth={1.5} name="Ask" isAnimationActive={false} />
                        <Line type="monotone"  dataKey="mid_price" stroke="var(--text-primary)" dot={false} strokeWidth={2}   name="Mid" isAnimationActive={false} />
                        <Line type="stepAfter" dataKey="best_bid" stroke="var(--success)"      dot={false} strokeWidth={1.5} name="Bid" isAnimationActive={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                {/* Panel 3: Spread Dynamics */}
                <div className="panel" style={{ animationDelay: '0.2s' }}>
                  <div className="panel-hd">Spread Dynamics (bps)</div>
                  <div style={{ height: 220 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={hist}>
                        <defs>
                          <linearGradient id="sg" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%"  stopColor="var(--accent-bright)" stopOpacity={0.28} />
                            <stop offset="95%" stopColor="var(--accent-bright)" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
                        <XAxis dataKey="timestamp" tickFormatter={fmtT} stroke="var(--text-muted)" fontSize={9} tickMargin={5} />
                        <YAxis stroke="var(--text-muted)" fontSize={9} width={35} tickMargin={5} />
                        <Tooltip contentStyle={ttStyle} labelFormatter={fmtT} />
                        <Area type="monotone" dataKey="spread_bps" stroke="var(--accent-bright)" fill="url(#sg)" strokeWidth={2} isAnimationActive={false} />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                {/* Panel 4: Flow Toxicity */}
                <div className="panel" style={{ animationDelay: '0.25s' }}>
                  <div className="panel-hd">Flow Toxicity (VPIN &amp; LOB)</div>
                  <div style={{ height: 220 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={hist}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
                        <XAxis dataKey="timestamp" tickFormatter={fmtT} stroke="var(--text-muted)" fontSize={9} tickMargin={5} />
                        <YAxis domain={[-1,1]} stroke="var(--text-muted)" fontSize={9} width={35} tickMargin={5} />
                        <Tooltip contentStyle={ttStyle} labelFormatter={fmtT} />
                        <ReferenceLine y={0.7}  stroke="var(--warning)" strokeDasharray="3 3" opacity={0.5} />
                        <ReferenceLine y={0.3}  stroke="var(--success)" strokeDasharray="3 3" opacity={0.4} />
                        <ReferenceLine y={-0.3} stroke="var(--danger)"  strokeDasharray="3 3" opacity={0.4} />
                        <Line type="monotone" dataKey="vpin"          stroke="var(--warning)"       dot={false} strokeWidth={2} name="VPIN"      isAnimationActive={false} />
                        <Line type="monotone" dataKey="lob_imbalance" stroke="var(--accent-bright)" dot={false} strokeWidth={2} name="Imbalance" isAnimationActive={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </div>

              {/* ── Row 3: Institutional Output (full width) ── */}
              <div className="row3-grid">
                <div className="panel" style={{ animationDelay: '0.3s', position: 'relative', overflow: 'hidden' }}>
                  <div className="panel-hd">
                    Institutional Output
                    {!isPro && <span className="pro-tag"><Lock size={10} /> PRO</span>}
                  </div>

                  {!isPro ? (
                    /* ── Paywall overlay ── */
                    <div className="paywall-overlay">
                      <Lock size={28} className="paywall-icon" />
                      <p className="paywall-title">Institutional Signals Locked</p>
                      <p className="paywall-desc">
                        Enter your <strong>PRO-QUANT-KEY</strong> in the sidebar to unlock full institutional
                        signals: BUY/SELL action, entry zone, TP targets, invalidation, execution trigger, and catalysts.
                      </p>
                      <div className="paywall-hint">
                        Free tier: Mid Price · Spread · LOB Imbalance · VPIN · Engine Signal
                      </div>
                    </div>
                  ) : (
                    <div className="inst-grid">
                      <div className="detail-card">
                        <span className="dc-label">Action</span>
                        <span className="dc-val">
                          <strong className={`text-${sig?.action === 'BUY' ? 'success' : sig?.action === 'SELL' ? 'danger' : 'warning'}`} style={{ fontSize: '1.1rem' }}>
                            {sig?.action}
                          </strong>
                          <span style={{ color: 'var(--text-muted)', marginLeft: '.5rem', fontSize: '.75rem' }}>{sig?.confidence}</span>
                        </span>
                      </div>
                      <div className="detail-card">
                        <span className="dc-label">Liquidity State</span>
                        <span className="dc-val">{sig?.liquidity_state}</span>
                      </div>
                      <div className="detail-card" style={{ gridColumn: '1/-1' }}>
                        <span className="dc-label">Market Catalysts</span>
                        <span className="dc-val">{sig?.catalysts}</span>
                      </div>
                      <div className="detail-card" style={{ gridColumn: '1/-1' }}>
                        <span className="dc-label">Institutional Read</span>
                        <span className="dc-val">{sig?.institutional_read}</span>
                      </div>
                      <div className="detail-card">
                        <span className="dc-label">Entry Zone</span>
                        <span className="dc-val mono">{sig?.entry_zone}</span>
                      </div>
                      <div className="detail-card">
                        <span className="dc-label">Targets (TP1 / TP2 / TP3)</span>
                        <span className="dc-val mono">{sig?.targets}</span>
                      </div>
                      <div className="detail-card" style={{ gridColumn: '1/-1' }}>
                        <span className="dc-label">Invalidation</span>
                        <span className="dc-val">{sig?.invalidation}</span>
                      </div>
                      <div className="detail-card" style={{ gridColumn: '1/-1' }}>
                        <span className="dc-label">Execution Trigger</span>
                        <span className="dc-val">{sig?.execution_trigger}</span>
                      </div>
                      {sig?.risk_note && (
                        <div className="detail-card" style={{ gridColumn: '1/-1', borderLeft: '2px solid var(--warning)' }}>
                          <span className="dc-label" style={{ color: 'var(--warning)' }}>Risk Note</span>
                          <span className="dc-val" style={{ color: 'var(--text-secondary)' }}>{sig.risk_note}</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}


