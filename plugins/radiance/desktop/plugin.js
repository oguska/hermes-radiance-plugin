// Radiance fleet panel for the Hermes desktop app.
// Talks to the radiance plugin's backend (/api/plugins/radiance): live model
// residency with load progress, VRAM per card, and lifecycle buttons — the
// desktop counterpart of reins' `reins providers fleet`.
import { host, useValue, useQuery, useQueryClient } from '@hermes/plugin-sdk';
import { Button, Badge, Tooltip } from '@hermes/plugin-sdk';
import { jsx } from 'react/jsx-runtime';

// The scoped backend ctx arrives in register(ctx); components read it through here.
let api = null;
let toldOnce = false;

const qk = ['radiance', 'fleet'];

const STATE_LABEL = {
  resident: 'resident', loading: 'loading', waiting: 'waiting',
  parked: 'parked', cold: 'cold', failed: 'failed',
};

function gib(bytes) {
  return bytes == null ? '?' : (bytes / (1 << 30)).toFixed(1);
}

function useFleet() {
  return useQuery({
    queryKey: qk,
    queryFn: async () => {
      try {
        const r = await api.rest('/fleet', { timeoutMs: 8000 });
        console.log('[radiance] poll ok:', JSON.stringify(r).slice(0, 160));
        if (!r || !r.ok) { if (!toldOnce) { toldOnce = true; host.notify({ kind: 'error', message: 'radiance poll bad payload: ' + JSON.stringify(r).slice(0, 140) }); } }
        return r;
      } catch (e) {
        const d = String((e && ((e.status ? 'HTTP ' + e.status + ' ' : '') + (e.message || ''))) || e);
        console.log('[radiance] poll ERR:', d);
        if (!toldOnce) { toldOnce = true; host.notify({ kind: 'error', message: 'radiance poll ERR ' + d.slice(0, 140) }); }
        throw e;
      }
    },
    refetchInterval: 2000,
    // Survive gateway restarts: keep polling unfocused, resume on focus/reconnect,
    // and don't inherit a global 'offline' pause after the app's WS door drops (networkMode).
    refetchIntervalInBackground: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
    networkMode: 'always',
    retry: 1,
  });
}

function Progress({ p }) {
  if (!p || !p.total_bytes) return null;
  const pct = Math.max(0, Math.min(100, Math.round((100 * (p.read_bytes || 0)) / p.total_bytes)));
  return jsx('div', {
    style: { height: 4, borderRadius: 2, background: 'var(--ui-stroke-secondary)', marginTop: 4 },
    children: jsx('div', {
      style: { height: 4, width: pct + '%', borderRadius: 2, background: 'var(--ui-accent)', transition: 'width .4s' },
    }),
  });
}

function ModelRow({ m, busy, act }) {
  const active = m.state === 'loading' || m.state === 'waiting';
  return jsx('div', {
    style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, padding: '6px 2px', borderBottom: '1px solid var(--ui-stroke-secondary)' },
    children: [
      jsx('span', {
        title: m.state + (m.waiting_for ? ' · waiting for ' + m.waiting_for : '') + (m.doing ? ' · ' + m.doing : '') + (m.error ? ' · ' + m.error : ''),
        style: { width: 8, height: 8, borderRadius: 4, flex: '0 0 auto', background: m.state === 'resident' ? 'var(--ui-accent)' : active ? 'orange' : 'var(--ui-text-quaternary)' },
      }),
      jsx('span', { style: { flex: '1 1 140px', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, children: m.id }),
      m.pinned ? Badge({ children: 'pinned' }) : null,
      m.state !== 'resident' && m.state !== 'cold'
        ? Badge({ children: STATE_LABEL[m.state] || m.state }) : null,
      m.waiting_for && m.state !== 'resident'
        ? jsx('span', { style: { fontSize: 11, color: 'var(--ui-text-quaternary)' }, children: 'for ' + m.waiting_for }) : null,
      jsx('span', {
        style: { display: 'flex', gap: 2 },
        children: ['load', 'park', 'unload', m.pinned ? 'unpin' : 'pin'].map((a) =>
          Tooltip({
            content: a + ' ' + m.id,
            children: Button({ size: 'icon', variant: 'ghost', disabled: busy, onClick: () => act(a, m.id), children: jsx('span', { style: { fontSize: 11 }, children: a }) }),
          }),
        ),
      }),
      active ? Progress({ p: m.load_progress }) : null,
    ].filter(Boolean),
  });
}

function FleetPane() {
  const q = useFleet();
  const qc = useQueryClient();
  const busyRef = { current: false };
  const act = async (action, model) => {
    busyRef.current = true;
    try {
      await api.rest('/admin', { method: 'POST', body: { action, model }, timeoutMs: 15000 });
      host.notify({ kind: 'info', message: 'radiance: ' + action + ' → ' + model });
    } catch (e) {
      host.notify({ kind: 'error', message: 'radiance ' + action + ' failed: ' + (e && e.message ? e.message : e) });
    } finally {
      busyRef.current = false;
      qc.invalidateQueries({ queryKey: qk });
    }
  };
  if (!q.data || !q.data.ok) {
    return jsx('div', { style: { padding: 12, color: 'var(--ui-text-quaternary)', fontSize: 12 }, children: 'Radiance unreachable' + (q.data && q.data.endpoint ? ' at ' + q.data.endpoint : '…') });
  }
  const f = q.data.fleet || {};
  const models = f.models || [];
  return jsx('div', {
    style: { padding: '8px 10px', fontSize: 12, overflowY: 'auto', height: '100%' },
    children: [
      jsx('div', {
        style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6, color: 'var(--ui-text-quaternary)' },
        children: [
          jsx('span', { children: (q.data.endpoint || '') + ' · v' + (f.version || '?') + ' · up ' + Math.round((f.uptime_s || 0) / 60) + 'm' }),
          Tooltip({ content: 'apply pending fleet-YAML changes', children: Button({ size: 'sm', variant: 'ghost', disabled: busyRef.current, onClick: () => act('reload', ''), children: 'reload' }) }),
        ],
      }),
      (f.cards || []).map((c) =>
        jsx('div', {
          style: { marginBottom: 4 },
          children: [
            jsx('div', { style: { display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--ui-text-secondary)' }, children: [jsx('span', { children: '#' + c.card + ' ' + (c.name || '') }), jsx('span', { children: gib(c.free_bytes) + ' / ' + gib(c.vram_bytes) + ' GiB free' })] }),
            jsx('div', { style: { height: 3, borderRadius: 2, background: 'var(--ui-stroke-secondary)' }, children: jsx('div', { style: { height: 3, borderRadius: 2, background: 'var(--ui-accent)', width: c.free_bytes == null || !c.vram_bytes ? '0%' : Math.round(100 * (1 - c.free_bytes / c.vram_bytes)) + '%' } }) }),
          ],
        }, c.card),
      ),
      models.map((m) => ModelRow({ m, busy: busyRef.current, act, key: m.id })),
    ],
  });
}

function Chip() {
  const q = useFleet();
  const model = useValue(host.state.model) || '';
  const name = typeof model === 'string' ? model : (model && (model.model || model.id)) || '';
  const f = (q.data && q.data.ok && q.data.fleet) || null;
  const m = f && (f.models || []).find((x) => x.id === name);
  const label = m ? name.split('/').pop() + ' · ' + m.state : 'radiance';
  return jsx('span', {
    title: m ? m.state + (m.waiting_for ? ' (waiting for ' + m.waiting_for + ')' : '') : 'radiance fleet',
    style: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, color: 'var(--ui-text-secondary)' },
    children: [
      jsx('span', { style: { width: 6, height: 6, borderRadius: 3, background: m && m.state === 'resident' ? 'var(--ui-accent)' : m && (m.state === 'loading' || m.state === 'waiting') ? 'orange' : 'var(--ui-text-quaternary)' } }),
      jsx('span', { children: label }),
    ],
  });
}

export default {
  id: 'radiance',
  name: 'Radiance Fleet',
  register(ctx) {
    api = ctx;
    ctx.register({ id: 'radiance.chip', area: 'statusBar.right', order: 50, render: () => jsx(Chip, {}) });
    ctx.register({
      id: 'radiance.pane', area: 'panes', order: 50, title: 'Radiance',
      data: { placement: 'right', width: '300px' },
      render: () => jsx(FleetPane, {}),
    });
  },
};