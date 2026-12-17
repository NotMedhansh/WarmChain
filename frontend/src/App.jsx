import { useCallback, useEffect, useRef, useState } from 'react'
import { API, IS_LOCAL, call, getToken, resizeImage, setToken } from './api.js'
import MapView from './MapView.jsx'

const TABS = ['Control room', 'Donate', 'Shelter needs', 'Inventory', 'Volunteer route']
const ago = (iso) => {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`
}

function useLiveState() {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const refresh = useCallback(async () => {
    try {
      setState(await call('GET', '/state'))
      setError('')
    } catch (e) {
      setError(`Cannot reach the API at ${API}. ${e.message}`)
    }
  }, [])
  useEffect(() => {
    refresh()
    const t = setInterval(() => { if (!document.hidden) refresh() }, 2000)
    return () => clearInterval(t)
  }, [refresh])
  return { state, error, refresh }
}

export default function App() {
  const { state, error, refresh } = useLiveState()
  const [tab, setTab] = useState(TABS[0])
  const [audit, setAudit] = useState(null)
  const [toast, setToast] = useState('')
  const say = (m) => { setToast(m); setTimeout(() => setToast(''), 5000) }

  const act = async (fn, ok) => {
    try { const r = await fn(); if (ok) say(typeof ok === 'function' ? ok(r) : ok); await refresh(); return r }
    catch (e) { say(e.message) }
  }
  const runAudit = () => act(async () => setAudit(await call('GET', '/audit')))
  useEffect(() => { runAudit() }, [state?.activity?.[0]?.sk]) // eslint-disable-line

  return (
    <div className="app">
      <header>
        <div className="brand"><span className="flame" />WarmChain
          <small>Winter clothing fulfilment for Gurgaon night shelters</small></div>
        <nav>{TABS.map((t) => (
          <button key={t} className={t === tab ? 'on' : ''} onClick={() => setTab(t)}>{t}</button>))}
        </nav>
      </header>

      <div className="chips">
        <span className="chip warn">DEMO DATA: shelters are fictional</span>
        {state?.config.vision_mode !== 'bedrock'
          ? <span className="chip warn">Photo tagging: SIMULATED (mock mode)</span>
          : <span className="chip ok">Photo tagging: Amazon Bedrock</span>}
        {state?.config.event_mode === 'inline'
          ? <span className="chip warn">LOCAL MODE: no AWS, events run in-process</span>
          : <span className="chip ok">Events: Amazon EventBridge</span>}
        {state?.zones.some((z) => z.simulated) && <span className="chip sim">Cold wave: SIMULATED</span>}
        {state?.zones.some((z) => z.forecast_source === 'seed') &&
          <span className="chip warn">Forecast: placeholder seed values</span>}
        {audit && <button className={`chip ${audit.ok ? 'ok' : 'bad'}`} onClick={runAudit}
          title="Recomputes every invariant from raw rows. Click to re-run.">
          Integrity: {audit.ok ? `OK, ${audit.items_held} items held, 0 double allocations`
            : `${audit.violations.length} VIOLATIONS`}</button>}
      </div>

      {error && <div className="banner">{error}</div>}
      {toast && <div className="toast" role="status">{toast}</div>}
      {!state ? <p className="loading">Loading…</p> : (
        <main>
          {tab === 'Control room' && <ControlRoom state={state} act={act} />}
          {tab === 'Donate' && <Donate state={state} act={act} />}
          {tab === 'Shelter needs' && <Needs state={state} act={act} />}
          {tab === 'Inventory' && <Inventory state={state} act={act} />}
          {tab === 'Volunteer route' && <RouteTab state={state} />}
        </main>
      )}
      <footer>
        Map data © OpenStreetMap contributors. Forecast data by Open-Meteo.com (CC BY 4.0).
        Coordinates are approximate. {IS_LOCAL && 'Running against a local in-memory backend.'}
      </footer>
    </div>
  )
}

function ControlRoom({ state, act }) {
  const [zone, setZone] = useState('z-badsh')
  const [temp, setTemp] = useState(2)
  const [token, setTok] = useState(getToken())
  const saveToken = (v) => { setTok(v); setToken(v) }
  const hot = state.zones.filter((z) => z.simulated)
  return (
    <div className="grid">
      <section className="card mapcard">
        <MapView state={state} />
        <div className="legend">
          <span><i style={{ background: '#7dd3fc' }} />above 9°</span>
          <span><i style={{ background: '#38bdf8' }} />7 to 9°</span>
          <span><i style={{ background: '#2563eb' }} />4 to 7°</span>
          <span><i style={{ background: '#7c3aed' }} />cold wave, 4° or below</span>
          <span><i className="ring" />shelter: allocated / needed</span>
        </div>
      </section>
      <aside>
        <section className="card">
          <h2>Demo controls <em>simulation</em></h2>
          <label>Admin token
            <input type="password" value={token} onChange={(e) => saveToken(e.target.value)}
              placeholder="set at deploy time" autoComplete="off" /></label>
          <div className="row">
            <label>Area
              <select value={zone} onChange={(e) => setZone(e.target.value)}>
                {state.zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
              </select></label>
            <label>Min °C
              <input type="number" value={temp} min="-5" max="15" onChange={(e) => setTemp(e.target.value)} /></label>
          </div>
          <button className="primary" onClick={() => act(
            () => call('POST', '/admin/coldwave', { zone_id: zone, temp_c: Number(temp) },
              { 'idempotency-key': crypto.randomUUID() }),
            'Simulated cold wave declared. Watch the map and the feed.')}>
            Trigger simulated cold wave</button>
          <div className="row">
            <button disabled={!hot.length} onClick={() => act(async () => {
              for (const z of hot) await call('POST', '/admin/coldwave/clear', { zone_id: z.id })
            }, 'Cold wave cleared')}>Clear cold wave</button>
            <button onClick={() => act(() => call('POST', '/admin/reset'), 'Demo reset to seed data')}>
              Reset demo</button>
          </div>
        </section>
        <section className="card">
          <h2>Priority queue</h2>
          <NeedList needs={state.needs.slice(0, 6)} />
        </section>
        <section className="card">
          <h2>Live activity</h2>
          <ul className="feed">
            {state.activity.slice(0, 14).map((a) => (
              <li key={a.sk} className={a.type}>
                <b>{a.type.replaceAll('_', ' ')}</b> {a.message}<time>{ago(a.at)}</time></li>))}
          </ul>
        </section>
      </aside>
    </div>
  )
}

function NeedList({ needs }) {
  return (
    <ul className="needs">
      {needs.map((n) => (
        <li key={n.id}>
          <div className="score" title="urgency x 10 + cold bonus">{Math.round(n.priority)}</div>
          <div className="grow">
            <b>{n.qty_needed} × {n.item_type} ({n.size})</b>
            <span>{n.shelter_name} · urgency {n.urgency} · {n.zone_name}</span>
            <div className="bar"><i style={{ width: `${(n.qty_allocated / n.qty_needed) * 100}%` }} /></div>
          </div>
          <div className="count">{n.qty_allocated}/{n.qty_needed}</div>
        </li>))}
    </ul>
  )
}

function Donate({ state, act }) {
  const { types, sizes, conditions } = state.config
  const [preview, setPreview] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const [form, setForm] = useState(null)
  const [done, setDone] = useState(null)
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }))
  const blank = { item_type: 'jacket', size: 'M', condition: 'good', zone_id: state.zones[0].id }

  const onFile = async (file) => {
    if (!file) return
    setDone(null); setBusy(true)
    try {
      const dataUrl = await resizeImage(file)
      setPreview(dataUrl)
      const r = await call('POST', '/items/analyze', { image_b64: dataUrl })
      setResult(r)
      setForm({ ...blank, ...(r.tags || {}), zone_id: blank.zone_id })
    } catch (e) {
      setResult({ source: 'manual', message: e.message, item_id: undefined })
      setForm(blank)
    } finally { setBusy(false) }
  }
  const confirm = () => act(async () => {
    const r = await call('POST', '/items', {
      item_id: result?.item_id, photo_key: result?.photo_key, tag_source: result?.source,
      item_type: form.item_type, size: form.size, condition: form.condition, zone_id: form.zone_id })
    setDone(r.item); setForm(null); setResult(null); setPreview('')
  })
  const live = done && state.items.find((i) => i.id === done.id)
  const shelter = live && state.shelters.find((s) => s.id === live.shelter_id)

  return (
    <div className="narrow">
      <section className="card">
        <h2>Donate a winter item</h2>
        <p>Take a photo. We suggest the type, size and condition, and you confirm before it enters inventory.</p>
        <input type="file" accept="image/*" onChange={(e) => onFile(e.target.files[0])} />
        {busy && <p className="loading">Looking at your photo…</p>}
        {preview && <img className="preview" src={preview} alt="Your donated item" />}
        {result && (
          <p className={`note ${result.source}`}>
            <b>{result.source === 'bedrock' ? 'AI suggestion (Amazon Bedrock)'
              : result.source === 'mock' ? 'SIMULATED tags (mock mode, no AI was used)' : 'Manual entry'}</b>
            {' '}{result.message}{result.tags?.notes && result.source === 'bedrock' ? ` "${result.tags.notes}"` : ''}
          </p>)}
        {form && (
          <>
            <div className="row">
              <label>Type<select value={form.item_type} onChange={(e) => set('item_type', e.target.value)}>
                {types.map((t) => <option key={t}>{t}</option>)}</select></label>
              <label>Size<select value={form.size} onChange={(e) => set('size', e.target.value)}>
                {sizes.map((t) => <option key={t}>{t}</option>)}</select></label>
              <label>Condition<select value={form.condition} onChange={(e) => set('condition', e.target.value)}>
                {conditions.map((t) => <option key={t}>{t}</option>)}</select></label>
            </div>
            <label>Pickup area<select value={form.zone_id} onChange={(e) => set('zone_id', e.target.value)}>
              {state.zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}</select></label>
            <button className="primary" onClick={confirm}>Confirm and add to inventory</button>
          </>)}
        {done && (
          <p className="note bedrock">
            <b>Thank you.</b> Your {done.item_type} is in inventory as {done.id}.{' '}
            {live?.status === 'REJECTED' ? 'It was marked poor condition, so it will not be sent to a shelter.'
              : shelter ? `It has been allocated to ${shelter.name}.`
                : 'No shelter needs it right now. It stays in stock until one does.'}
          </p>)}
      </section>
    </div>
  )
}

function Needs({ state, act }) {
  const { types, sizes } = state.config
  const [f, setF] = useState({ shelter_id: state.shelters[0].id, item_type: 'blanket', size: 'ANY', qty: 2, urgency: 3 })
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }))
  return (
    <div className="grid">
      <section className="card">
        <h2>All needs, ranked</h2>
        <p className="hint">Priority = urgency × 10 + 2 for each degree below 15 °C + 25 during a cold wave (4 °C or below).</p>
        <NeedList needs={state.needs} />
      </section>
      <aside>
        <section className="card">
          <h2>Post a need</h2>
          <label>Shelter<select value={f.shelter_id} onChange={(e) => set('shelter_id', e.target.value)}>
            {state.shelters.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          <div className="row">
            <label>Item<select value={f.item_type} onChange={(e) => set('item_type', e.target.value)}>
              {types.map((t) => <option key={t}>{t}</option>)}</select></label>
            <label>Size<select value={f.size} onChange={(e) => set('size', e.target.value)}>
              {['ANY', ...sizes].map((t) => <option key={t}>{t}</option>)}</select></label>
          </div>
          <div className="row">
            <label>Quantity<input type="number" min="1" max="500" value={f.qty}
              onChange={(e) => set('qty', e.target.value)} /></label>
            <label>Urgency (1 to 5)<input type="number" min="1" max="5" value={f.urgency}
              onChange={(e) => set('urgency', e.target.value)} /></label>
          </div>
          <button className="primary" onClick={() => act(
            () => call('POST', '/needs', { ...f, need_id: `n-${crypto.randomUUID().slice(0, 12)}` }),
            'Need posted. Matching stock is allocated automatically.')}>Post need</button>
        </section>
      </aside>
    </div>
  )
}

function Inventory({ state, act }) {
  const shelter = Object.fromEntries(state.shelters.map((s) => [s.id, s.name]))
  return (
    <section className="card">
      <h2>Inventory <em>{state.items.length} items</em></h2>
      <p className="hint">{Object.entries(state.stats).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(' · ')}.
        Shipped items can no longer be reallocated.</p>
      <div className="tablewrap"><table>
        <thead><tr><th>Item</th><th>Type</th><th>Size</th><th>Condition</th><th>Tagged by</th>
          <th>Status</th><th>Shelter</th><th /></tr></thead>
        <tbody>{state.items.map((i) => (
          <tr key={i.id}>
            <td><code>{i.id}</code></td><td>{i.item_type}</td><td>{i.size}</td><td>{i.condition}</td>
            <td>{i.tag_source === 'mock' ? 'simulated' : i.tag_source}</td>
            <td><span className={`status ${i.status}`}>{i.status}</span></td>
            <td>{shelter[i.shelter_id] || ''}</td>
            <td>{i.status === 'ALLOCATED' && (
              <button onClick={() => act(() => call('POST', `/items/${i.id}/ship`), 'Marked as shipped')}>
                Mark shipped</button>)}</td>
          </tr>))}</tbody>
      </table></div>
    </section>
  )
}

function RouteTab({ state }) {
  const [route, setRoute] = useState(null)
  const sig = state.items.filter((i) => i.status === 'ALLOCATED').map((i) => i.id + i.shelter_id).join()
  const last = useRef('')
  useEffect(() => {
    if (sig === last.current) return
    last.current = sig
    call('GET', '/route').then(setRoute).catch(() => {})
  }, [sig])
  return (
    <div className="grid">
      <section className="card mapcard"><MapView state={state} route={route} /></section>
      <aside><section className="card">
        <h2>Volunteer run {route && <em>{route.total_km} km</em>}</h2>
        <p className="hint">Heuristic route (nearest neighbour + 2-opt), not OR-Tools. Distances are
          straight-line, not road distance. All pickups come before deliveries.</p>
        <ol className="stops">
          <li><b>Start</b> {state.hub.name}</li>
          {route?.stops.map((s) => (
            <li key={s.kind + s.id}><b className={s.kind}>{s.kind === 'pickup' ? 'Pick up' : 'Deliver'} {s.items}</b>
              {' '}{s.name}<span>{s.leg_km} km</span></li>))}
        </ol>
        {route && !route.stops.length && <p>No allocated items are waiting to ship.</p>}
      </section></aside>
    </div>
  )
}
