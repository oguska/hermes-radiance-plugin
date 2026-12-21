// Run with Node and the Hermes Desktop checkout's existing dependencies.
const assert = require('node:assert/strict');
const requireApp = require('node:module').createRequire(
  (process.env.HERMES_DESKTOP || require('node:os').homedir() + '/.hermes/hermes-agent/apps/desktop') + '/package.json');
const { JSDOM } = requireApp('jsdom');
const dom = new JSDOM('<main></main>');
global.window = dom.window;
global.document = window.document;
global.IS_REACT_ACT_ENVIRONMENT = true;
const { act } = requireApp('react');
const { jsx } = requireApp('react/jsx-runtime');
const root = requireApp('react-dom/client').createRoot(document.querySelector('main'));
const messages = [];
const model = { id: 'q', state: 'cold' };
let currentQuery;
for (const key of ['Node', 'Element', 'HTMLElement', 'HTMLInputElement', 'NodeFilter', 'MutationObserver', 'CustomEvent', 'Event', 'getComputedStyle']) global[key] = window[key];
const pop = requireApp('radix-ui').Popover;
const calls = [];
const sdk = {
  Popover: pop.Root, PopoverTrigger: pop.Trigger, PopoverContent: pop.Content,
  atom: value => ({ get: () => value, set: next => { value = next; } }),
  useValue: value => value?.get ? value.get() : value,
  host: { notify: m => messages.push(m) },
  useQuery: () => currentQuery || ({ data: { ok: true, fleet: { models: [model] } } }),
  useQueryClient: () => ({ invalidateQueries() {}, getQueryData: () => ({ ok: true, fleet: { models: [model] } }) }),
  Button: ({ children, disabled, onClick, title }) => jsx('button', { children, disabled, onClick, title }),
  Badge: props => jsx('span', props),
  Codicon: ({ name }) => jsx('i', { 'data-icon': name }),
  SearchField: ({ placeholder }) => jsx('input', { placeholder }),
};
const source = require('node:fs').readFileSync('plugins/radiance/desktop/plugin.js', 'utf8')
  .replace(/^import (.*) from '(.*)';$/gm, 'const $1 = load("$2");')
  .replace('export default', 'return');
const plugin = Function('load', source)(name => name === '@hermes/plugin-sdk' ? sdk : requireApp(name));
let pane, chip;
plugin.register({
  register(item) { if (item.area === 'panes') pane = item; else if (item.area === 'statusBar.right') chip = item; },
  async rest(path, options) { calls.push(options.body); if (calls.length === 1) model.state = 'loading'; if (calls.length > 1) return { ok: true }; throw Error('502: {"detail":"unreachable: timed out"}'); },
});
const render = () => act(async () => root.render(pane.render()));
(async () => {
  await render();
  assert.equal(document.querySelector('h2')?.textContent, 'Radiance');
  assert(document.querySelector('input'));
  await act(async () => document.querySelector('button[title="Load q"]').click());
  assert(!messages.some(m => m.kind === 'error'), JSON.stringify(messages));
  assert.deepEqual(messages, [], 'Fleet already confirms loading');
  await render();
  assert(document.querySelector('progress:not([value])'));
  model.load_progress = { phase: 'weights', read_bytes: 3250000000, total_bytes: 13000000000 };
  await render();
  assert.match(document.body.textContent, /weights.*25%/);
  assert(document.body.textContent.includes('3.25 / 13.00 GB'));
  model.state = 'resident';
  await render();
  assert.match(document.body.textContent, /resident/);
  assert(!document.querySelector('progress'));
  const fleet = { models: [model, { id: 'b', state: 'cold', waiting: 2 }], uptime_s: 600,
    cards: [{ card: 0, free_bytes: 2 ** 30, vram_bytes: 2 ** 34 }] };
  const query = currentQuery = { data: { ok: true, fleet } };
  let revealed;
  sdk.host.state = { model: 'other-provider' };
  sdk.host.revealPane = id => { revealed = id; };
  const draw = () => act(async () => root.render(chip.render()));
  await draw();
  assert.match(document.body.textContent, /q · 1\/2/);
  const button = document.querySelector('button');
  for (const field of ['Resident: q', 'Queue: 2', '1.0 / 16.0 GiB', '10m']) assert(button.title.includes(field), field);
  const click = async label => act(async () => {
    const item = [...document.querySelectorAll('button')].find(b => b.textContent === label || b.title === label || b.title.startsWith(label[0].toUpperCase() + label.slice(1) + ' '));
    assert(item && !item.disabled, label);
    item.click();
  });
  await act(async () => button.click());
  assert(document.querySelector('[role="dialog"]'), 'Ribbon should open quick controls');
  assert.match(document.body.textContent, /2 queued/);
  assert(!document.querySelector('input'), 'Short ribbon list starts without a search bar');
  assert(document.querySelector('button[title="Load b"] [data-icon="play"]'));
  await click('Search models');
  assert(document.querySelector('input'));
  await click('load');
  assert.deepEqual(calls.at(-1), { action: 'load', model: 'b' });
  for (const action of ['park', 'pin']) {
    await click(action);
    assert.deepEqual(calls.at(-1), { action, model: 'q' });
  }
  model.pinned = true;
  await draw();
  await click('unpin');
  assert.deepEqual(calls.at(-1), { action: 'unpin', model: 'q' });
  model.pinned = false;
  await draw();
  await click('unload');
  assert.equal(calls.at(-1).action, 'unpin');
  await click('Confirm unload');
  assert.deepEqual(calls.at(-1), { action: 'unload', model: 'q' });
  await click('Open pane');
  assert.equal(revealed, pane.id);
  fleet.models[1].state = 'loading';
  fleet.models[1].load_progress = model.load_progress;
  await draw();
  assert.match(button.textContent, /b · 25%/);
  assert(button.title.includes('3.25 / 13.00 GB'));
  await act(async () => button.click());
  assert(document.querySelector('[role=dialog]').textContent.includes('3.25 / 13.00 GB'));
  await act(async () => button.click());
  fleet.models.forEach(m => { m.state = 'cold'; });
  await draw();
  assert.match(button.textContent, /idle/);
  query.isError = true;
  await draw();
  assert.match(button.textContent, /offline/);
  console.log('Ribbon click, tooltip and fleet states passed');
  await act(async () => root.unmount());
  console.log('Pane timeout → loading → resident passed');
})();
