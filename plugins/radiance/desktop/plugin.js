// Radiance fleet panel for the Hermes desktop app.
// Talks to the radiance plugin's backend (/api/plugins/radiance): live model
// residency with load progress, VRAM per card, and lifecycle buttons — the
// desktop counterpart of reins' `reins providers fleet`.
import { host, useValue, useQuery, useQueryClient } from '@hermes/plugin-sdk';
import { Button, Codicon, SearchField, Popover, PopoverTrigger, PopoverContent, atom } from '@hermes/plugin-sdk';
import { jsx, jsxs } from 'react/jsx-runtime';
import { useState } from 'react';

// The scoped backend ctx arrives in register(ctx); components read it through here.
let api = null;
let toldOnce = false;

const qk = ['radiance', 'fleet'];

const symbols = { load: 'play', park: 'debug-pause', unload: 'debug-stop', pin: 'pin', unpin: 'pinned' };
const muted = { color: 'var(--ui-text-secondary)', fontSize: 12, fontVariantNumeric: 'tabular-nums' };
const line = { display: 'flex', alignItems: 'center', gap: 6 };
const truncate = { minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' };
const online = 'var(--portal-status-online, var(--ui-success))';
const pending = 'var(--portal-status-attention, var(--ui-status-warning))';
const fault = 'var(--portal-status-error-ink, var(--ui-status-error))';

function iconButton(name, title, onClick, disabled = false, selected = false) {
  return jsx(Button, {
    size: 'icon', variant: selected ? 'secondary' : 'ghost', title, 'aria-label': title, onClick, disabled,
    style: { width: 26, height: 26, padding: 0, borderRadius: 5 },
    children: jsx(Codicon, { name, size: 15 }),
  }, title);
}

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

function loadSize(p) {
  const gb = bytes => (bytes / 1e9).toFixed(2);
  const read = Number.isFinite(p?.read_bytes) && p.read_bytes >= 0;
  if (p?.total_bytes > 0) {
    return `${read ? gb(p.read_bytes) : '—'} / ${gb(p.total_bytes)} GB`;
  }
  return read ? `${gb(p.read_bytes)} GB read` : '';
}

function loadPercent(p) {
  return p?.total_bytes > 0 && Number.isFinite(p.read_bytes)
    ? Math.min(100, Math.max(0, Math.round(100 * p.read_bytes / p.total_bytes))) : undefined;
}

function ModelRow({ m, busy, act, compact }) {
  const [confirm, setConfirm] = useState(false);
  const resident = m.state === 'resident';
  const active = m.state === 'loading' || m.state === 'waiting';
  const locked = m.pinned || m.in_flight > 0 || m.waiting > 0;
  const color = resident ? online : active ? pending : m.state === 'failed' ? fault : 'var(--ui-text-tertiary)';
  const pct = loadPercent(m.load_progress);
  const progress = [m.load_progress?.phase || m.doing, m.waiting_for && `Waiting for ${m.waiting_for}`,
    loadSize(m.load_progress), pct != null && `${pct}%`].filter(Boolean).join(' · ');
  const meta = [m.state, m.pinned && 'pinned', m.in_flight > 0 && `${m.in_flight} running`,
    m.waiting > 0 && `${m.waiting} queued`, m.charge_bytes_per_card > 0 && `${gib(m.charge_bytes_per_card)} GiB/GPU`,
    m.tp > 1 && `TP ${m.tp}`].filter(Boolean).join(' · ');
  const actions = [!active && (resident ? 'park' : 'load'), !active && m.state !== 'cold' && 'unload',
    m.pinned ? 'unpin' : 'pin'].filter(Boolean);
  return jsxs('div', {
    style: { borderRadius: 6, padding: compact ? '6px 7px' : '10px 8px', marginBlock: 2,
      background: resident || active ? 'var(--ui-bg-quaternary)' : undefined },
    children: [
      jsxs('div', { style: line, children: [
        jsx('span', { style: { width: 6, height: 6, flexShrink: 0, borderRadius: '50%', background: color } }),
        jsxs('div', { title: `${m.id} — ${meta}`, style: { minWidth: 0, flex: 1 }, children: [
          jsx('div', { style: { ...truncate, fontWeight: 500 }, children: m.id }),
          !compact && jsx('div', { style: { ...muted, overflowWrap: 'anywhere' }, children: meta }),
        ] }),
        !confirm && jsx('div', { style: { ...line, gap: 1 }, children: actions.map(action => {
          const hint = action === 'pin' && m.state === 'cold' ? ' (also loads model)' : '';
          const title = action[0].toUpperCase() + action.slice(1) + ' ' + m.id + hint;
          return iconButton(symbols[action], title, () => action === 'unload' ? setConfirm(true) : act(action, m.id),
            busy || (locked && ['park', 'unload'].includes(action)), action === 'unpin');
        }) }),
      ] }),
      compact && (active || m.state === 'failed' || m.state === 'parked') && jsx('div', { style: muted, children: m.state }),
      active && jsx('div', { style: muted, children: progress || 'Waiting for progress…' }),
      active && jsx('progress', { max: 100, value: pct, 'aria-label': m.id + ' load progress',
        style: { width: '100%', height: 5, accentColor: 'var(--ui-accent)' } }),
      m.error && jsx('div', { style: { color: fault, overflowWrap: 'anywhere' }, children: String(m.error) }),
      confirm && jsxs('div', { style: { ...line, justifyContent: 'flex-end', flexWrap: 'wrap' }, children: [
        jsx(Button, { size: 'sm', variant: 'ghost', onClick: () => setConfirm(false), children: 'Cancel' }),
        jsx(Button, { size: 'sm', variant: 'destructiveOutline', disabled: busy || locked || active,
          onClick: () => { setConfirm(false); act('unload', m.id); }, children: 'Confirm unload' }),
      ] }),
    ],
  });
}

function Device({ card: c, compact }) {
  const free = `${gib(c.free_bytes)} / ${gib(c.vram_bytes)} GiB free`;
  const sensors = [c.temp_c != null && `${c.temp_c} °C`, c.power_w != null && `${Math.round(c.power_w)} W`].filter(Boolean).join(' · ');
  return jsxs('div', { style: { ...muted, marginBlock: compact ? 5 : 12 }, title: `${c.name || ''} · ${free} · ${sensors}`, children: [
    jsxs('div', { style: line, children: [
      jsx('span', { style: { ...truncate, flex: 1 }, children: `GPU ${c.card}` + (compact ? '' : ` · ${c.name || ''}`) }),
      jsx('span', { children: compact ? free : sensors }),
    ] }),
    c.vram_bytes > 0 && c.free_bytes != null && jsx('div', { style: { height: 3, marginBlock: 4, borderRadius: 3, background: 'var(--ui-stroke-secondary)' },
      children: jsx('div', { style: { height: '100%', borderRadius: 3, background: 'var(--ui-text-secondary)',
        width: `${Math.max(0, Math.min(100, 100 * (1 - c.free_bytes / c.vram_bytes)))}%` } }),
    }),
    !compact && free,
  ] });
}

const adminBusy = atom(false);

function FleetPane() {
  const q = useFleet();
  return jsx(FleetControls, { q });
}

function FleetControls({ q, openPane }) {
  const qc = useQueryClient();
  const busy = useValue(adminBusy);
  const [filter, setFilter] = useState('');
  const act = async (action, model) => {
    if (adminBusy.get()) return;
    adminBusy.set(true);
    const mayLoad = action === 'load' || action === 'pin';
    let uncertain = false;
    try {
      const response = await api.rest('/admin', { method: 'POST', body: { action, model }, timeoutMs: mayLoad ? 130000 : 15000 });
      if (response?.unconfirmed) { uncertain = true; return; }
      if (!response?.ok) throw new Error(response?.error || 'Request rejected');
      host.notify({ kind: 'info', message: `Radiance: ${action} request accepted ${model}` });
    } catch (e) {
      const message = String(e?.message || e);
      // Older gateways wrap Radiance read timeouts in HTTP 502.
      if (mayLoad && /timed?\s*out|deadline exceeded/i.test(message)) { uncertain = true; return; }
      host.notify({ kind: 'error', message: `Radiance ${action} failed: ${message}` });
    } finally {
      try {
        await qc.invalidateQueries({ queryKey: qk });
        if (uncertain) {
          const snapshot = qc.getQueryData(qk);
          const current = snapshot?.ok && snapshot.fleet?.models?.find(m => m.id === model);
          const confirmed = action === 'pin' ? current?.pinned :
            ['loading', 'waiting', 'resident'].includes(current?.state);
          if (!confirmed) {
            const failed = current?.state === 'failed';
            host.notify({ kind: failed ? 'error' : 'info', message: failed
              ? `Radiance: ${model} failed. ${current.error || ''}`
              : `Radiance: ${action} for ${model} not confirmed. Check fleet before retrying.` });
          }
        }
      } finally {
        adminBusy.set(false);
      }
    }
  };
  const f = !q.isError && q.data?.ok && q.data.fleet;
  const models = f?.models || [];
  const compact = !!openPane;
  const [searching, setSearching] = useState(!compact);
  const visible = models.filter(m => m.id.toLowerCase().includes(filter.trim().toLowerCase()));
  const live = visible.filter(m => ['resident', 'loading', 'waiting'].includes(m.state));
  const rest = visible.filter(m => !live.includes(m));
  const total = key => models.reduce((n, m) => n + (m[key] || 0), 0);
  const server = `${q.data?.endpoint || ''} · v${f?.version || '?'} · up ${Math.floor((f?.uptime_s || 0) / 60)}m`;
  const group = (title, rows) => rows.length > 0 && jsxs('section', { children: [
    jsx('h3', { style: { ...muted, fontWeight: 500, margin: '12px 7px 3px' }, children: `${title}  ·  ${rows.length}` }),
    rows.map(m => jsx(ModelRow, { m, busy, act, compact }, m.id + ':' + m.state)),
  ] });
  return jsxs('div', {
    style: { padding: compact ? '4px 3px' : '30px 14px 16px', boxSizing: 'border-box', fontSize: compact ? 13 : 14,
      lineHeight: 1.45, fontFamily: 'var(--portal-font-body, inherit)', color: 'var(--ui-text-primary)',
      overflowY: 'auto', height: compact ? 'auto' : '100%' },
    children: [
      jsxs('header', { style: { ...line, gap: 2, paddingInline: 6 }, children: [
        jsx('h2', { title: server, style: { margin: 0, flex: 1, fontSize: compact ? 15 : 27, fontWeight: compact ? 600 : 400,
          fontFamily: compact ? 'inherit' : 'var(--portal-font-display, inherit)' }, children: 'Radiance' }),
        iconButton('refresh', 'Refresh fleet', () => q.refetch()),
        compact && iconButton('search', 'Search models', () => { setSearching(!searching); setFilter(''); }, false, searching),
        compact && iconButton('layout-sidebar-right', 'Open pane', openPane),
      ] }),
      !f && jsx('div', { style: muted, children: q.isPending ? 'Connecting…' : 'Fleet unavailable. Refresh to retry.' }),
      f && jsxs('div', { children: [
        jsx('div', { style: { ...muted, margin: '3px 7px 10px' }, children:
          `${models.filter(m => m.state === 'resident').length}/${models.length} resident · ${total('in_flight')} running · ${total('waiting')} queued` }),
        !compact && jsx('h3', { style: { ...muted, margin: '16px 7px 0', fontWeight: 500 }, children: 'Devices' }),
        jsx('div', { style: { paddingInline: 7, marginBottom: 12 }, children:
          (f.cards || []).map(card => jsx(Device, { card, compact }, card.card)) }),
        searching && jsx(SearchField, { placeholder: 'Filter models', value: filter, onChange: setFilter, onClear: () => setFilter('') }),
        visible.length === 0 && jsx('div', { style: muted, children: 'No matching models' }),
        group('Active', live), group('Other models', rest),
        !compact && jsxs('footer', { style: { ...muted, borderTop: '1px solid var(--ui-stroke-secondary)', marginTop: 16, padding: '12px 7px', overflowWrap: 'anywhere' }, children: [
          jsx('div', { children: server }),
          jsx(Button, { size: 'sm', variant: 'text', disabled: busy, onClick: () => act('reload', ''), children: 'Reload config' }),
        ] }),
      ] }),
    ],
  });
}

const PANE_ID = 'radiance.pane';

function Chip() {
  const [open, setOpen] = useState(false);
  const q = useFleet();
  const model = useValue(host.state.model);
  const name = typeof model === 'string' ? model : model?.model || model?.id;
  const fleet = !q.isError && q.data?.ok && q.data.fleet;
  const models = fleet?.models || [];
  const resident = models.filter(m => m.state === 'resident');
  const active = models.find(m => m.state === 'loading') || models.find(m => m.state === 'waiting');
  const selected = resident.find(m => m.id === name) || resident[0];
  let label = 'Radiance · idle';
  let color = 'var(--ui-text-quaternary)';
  if (!fleet) {
    label = q.isPending ? 'Radiance · connecting' : 'Radiance · offline';
    if (!q.isPending) color = 'var(--portal-status-error-ink, var(--ui-status-error))';
  } else if (active) {
    const pct = loadPercent(active.load_progress);
    label = `${active.id} · ${pct == null ? active.state : pct + '%'}`;
    color = 'var(--portal-status-attention, var(--ui-status-warning))';
  } else if (selected) {
    label = `${selected.id} · ${resident.length}/${models.length}`;
    color = 'var(--ui-success, var(--ui-green))';
  }
  const title = ['Show Radiance fleet', label];
  if (fleet) {
    const size = loadSize(active?.load_progress);
    if (size) title.push(size);
    title.push(`Resident: ${resident.map(m => m.id).join(', ') || 'none'}`,
      `Queue: ${models.reduce((sum, m) => sum + (m.waiting || 0), 0)}`,
      ...((fleet.cards || []).map(c => `GPU ${c.card}: ${gib(c.free_bytes)} / ${gib(c.vram_bytes)} GiB free`)),
      `Uptime: ${Math.floor((fleet.uptime_s || 0) / 60)}m`);
  }
  const trigger = jsxs('button', {
    type: 'button', title: title.join('\n'), 'aria-label': `Show Radiance fleet: ${label}`,
    style: { display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11, cursor: 'pointer',
      color: 'var(--ui-text-secondary)', border: 0, padding: 0, background: 'transparent' },
    children: [
      jsx('span', { style: { width: 6, height: 6, borderRadius: 3, background: color } }),
      jsx('span', { style: { ...truncate, maxWidth: '22ch', fontFamily: 'var(--portal-font-signal, inherit)' }, children: label }),
      jsx(Codicon, { name: open ? 'chevron-down' : 'chevron-up', size: 12 }),
    ],
  });
  return jsxs(Popover, { open, onOpenChange: setOpen, children: [
    jsx(PopoverTrigger, { asChild: true, children: trigger }),
    jsx(PopoverContent, { variant: 'menu', side: 'top', align: 'end', sideOffset: 8, 'aria-label': 'Radiance fleet controls',
      style: { width: 'min(350px, 92vw)', maxHeight: 'min(72vh, var(--radix-popover-content-available-height))', overflowY: 'auto' },
      children: jsx(FleetControls, { q, openPane: () => { setOpen(false); host.revealPane(PANE_ID); } }),
    }),
  ] });
}

export default {
  id: 'radiance',
  name: 'Radiance Fleet',
  register(ctx) {
    api = ctx;
    ctx.register({ id: 'radiance.chip', area: 'statusBar.right', order: 50, render: () => jsx(Chip, {}) });
    ctx.register({
      id: PANE_ID, area: 'panes', order: 50, title: 'Radiance',
      data: { placement: 'right', width: '300px' },
      render: () => jsx(FleetPane, {}),
    });
  },
};