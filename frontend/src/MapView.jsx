import L from 'leaflet'
import { useEffect, useRef } from 'react'

const tempColor = (t) => (t <= 4 ? '#7c3aed' : t <= 7 ? '#2563eb' : t <= 9 ? '#38bdf8' : '#7dd3fc')

function shelterStats(state) {
  const out = {}
  for (const s of state.shelters) out[s.id] = { needed: 0, held: 0 }
  for (const n of state.needs) {
    if (!out[n.shelter_id]) continue
    out[n.shelter_id].needed += n.qty_needed
    out[n.shelter_id].held += n.qty_allocated
  }
  return out
}

export default function MapView({ state, route }) {
  const el = useRef(null)
  const map = useRef(null)
  const layer = useRef(null)
  const prev = useRef({})
  const fitted = useRef(false)

  useEffect(() => {
    map.current = L.map(el.current, { zoomControl: true, scrollWheelZoom: false })
      .setView([28.452, 77.05], 12)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map.current)
    layer.current = L.layerGroup().addTo(map.current)
    return () => map.current.remove()
  }, [])

  useEffect(() => {
    if (!state || !layer.current) return
    const g = layer.current
    g.clearLayers()
    const stats = shelterStats(state)
    if (!fitted.current && state.zones.length) {
      map.current.fitBounds(L.latLngBounds(state.zones.map((z) => [z.lat, z.lon])).pad(0.12))
      fitted.current = true
    }

    for (const z of state.zones) {
      L.circle([z.lat, z.lon], {
        radius: 1100, color: tempColor(z.effective_min_c), weight: z.cold_wave ? 3 : 1,
        fillColor: tempColor(z.effective_min_c), fillOpacity: z.cold_wave ? 0.38 : 0.16,
        className: z.cold_wave ? 'zone-cold' : '',
      }).bindTooltip(
        `<b>${z.name}</b><br>Min ${z.effective_min_c.toFixed(1)} °C` +
        (z.simulated ? '<br><b>SIMULATED cold wave</b>' : `<br>source: ${z.forecast_source}`),
      ).addTo(g)
      L.marker([z.lat, z.lon], {
        interactive: false,
        icon: L.divIcon({ className: 'zone-label', iconSize: [110, 30], iconAnchor: [55, -30],
          html: `${z.name}<span>${z.effective_min_c.toFixed(1)}°${z.simulated ? ' SIM' : ''}</span>` }),
      }).addTo(g)
    }

    if (!route) {
      for (const s of state.shelters) {
        const st = stats[s.id]
        if (st.held > 0) {
          L.polyline([[state.hub.lat, state.hub.lon], [s.lat, s.lon]], {
            color: '#f59e0b', weight: 1 + st.held * 0.8, opacity: 0.55, dashArray: '6 6',
          }).addTo(g)
        }
      }
    }

    for (const s of state.shelters) {
      const st = stats[s.id]
      const pct = st.needed ? Math.round((st.held / st.needed) * 100) : 0
      const changed = prev.current[s.id] !== undefined && prev.current[s.id] !== st.held
      const dir = changed ? (st.held > prev.current[s.id] ? 'up' : 'down') : ''
      prev.current[s.id] = st.held
      L.marker([s.lat, s.lon], {
        icon: L.divIcon({ className: '', iconSize: [46, 46], iconAnchor: [23, 23],
          html: `<div class="shelter ${dir}" style="--pct:${pct}"><b>${st.held}</b><i>/${st.needed}</i></div>` }),
      }).bindTooltip(`<b>${s.name}</b><br>${st.held} of ${st.needed} items allocated`).addTo(g)
    }

    L.marker([state.hub.lat, state.hub.lon], {
      icon: L.divIcon({ className: '', iconSize: [30, 30], iconAnchor: [15, 15], html: '<div class="hub">H</div>' }),
    }).bindTooltip(state.hub.name).addTo(g)

    if (route && route.stops.length) {
      const pts = [[route.hub.lat, route.hub.lon], ...route.stops.map((s) => [s.lat, s.lon])]
      L.polyline(pts, { color: '#0f766e', weight: 4, opacity: 0.85 }).addTo(g)
      route.stops.forEach((s, i) => {
        L.marker([s.lat, s.lon], {
          zIndexOffset: 1000,
          icon: L.divIcon({ className: '', iconSize: [24, 24], iconAnchor: [12, 34],
            html: `<div class="stop ${s.kind}">${i + 1}</div>` }),
        }).bindTooltip(`${i + 1}. ${s.kind === 'pickup' ? 'Pick up' : 'Deliver'} ${s.items} at ${s.name}`).addTo(g)
      })
    }
  }, [state, route])

  return <div ref={el} className="map" />
}
