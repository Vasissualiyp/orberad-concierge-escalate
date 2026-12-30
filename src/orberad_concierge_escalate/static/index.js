// The button under a finished turn of the concierge, and what became of a conversation that was
// sent. The sheet is loaded on the first press.

import { offer, statusText } from './ccesclogic.js';

const BASE = '/api/x/concierge-escalate';
const BATCH = 60;

function button(cls, text, testid, onclick) {
  const node = document.createElement('button');
  node.type = 'button';
  node.className = cls;
  node.textContent = text;
  node.dataset.testid = testid;
  node.addEventListener('click', onclick);
  return node;
}

/** What the server says of the turns on screen; asked once for all that appear together. */
function store(sdk) {
  const views = new Set();
  const info = new Map();
  let on = false;
  let queued = false;
  let seq = 0;

  const promoted = () => {
    try {
      return !!sdk.services.get('concierge', '>=1.1,<2').promoted();
    } catch {
      return false;
    }
  };

  async function load() {
    queued = false;
    const n = ++seq;
    const ids = [...new Set([...views].map((v) => v.turn().id))];
    let enabled = false;
    const found = [];
    try {
      for (let i = 0; i < ids.length; i += BATCH) {
        const turns = ids.slice(i, i + BATCH).join(',');
        const answer = await sdk.api.get(`${BASE}/state`, { turns });
        enabled = answer.on;
        found.push(...Object.entries(answer.turns));
      }
    } catch (error) {
      enabled = on && error.status !== 403; // 403: not for this device; else what was known stays
    }
    if (n !== seq) return;
    on = enabled;
    for (const [id, value] of found) info.set(id, value);
    for (const view of views) view.paint();
  }

  const ask = () => {
    if (queued) return;
    queued = true;
    setTimeout(load, 50);
  };
  sdk.events.on('x.concierge-escalate.changed', ask);
  sdk.events.on('x.concierge.changed', ask);

  return {
    ask,
    add(view) {
      views.add(view);
      ask();
      return () => views.delete(view);
    },
    env(id) {
      const said = info.get(id);
      return {
        on: on && !!said,
        promoted: promoted(),
        reasons: said?.reasons,
        escalations: said?.entry ? [{ turn: id, ...said.entry }] : [],
      };
    },
  };
}

function footer(sdk, shared, host, turn) {
  let m = turn;
  let drawn = '';
  const open = async (opts) => {
    const sheet = await import('./ccesc.js');
    sheet.open(sdk, m.id, { ...opts, done: shared.ask });
  };
  const link = (o) => {
    const node = document.createElement('a');
    node.className = 'ce-sent';
    node.dataset.testid = 'ce-sent';
    node.href = '#';
    node.textContent = `Sent to ${o.sid}`;
    node.addEventListener('click', (event) => {
      event.preventDefault();
      sdk.nav.go(sdk.nav.agent(o.ref));
    });
    return node;
  };
  const parts = (o, entry) => {
    if (o.button) {
      const cls = o.strong ? 'btn ce-send ce-strong' : 'btn quiet ce-send';
      const send = button(cls, o.label, 'ce-send', () => void open({}));
      send.title = o.title;
      return [send];
    }
    if (o.status === 'sent') return [link(o)];
    const said = document.createElement('span');
    said.className = 'ce-status';
    said.dataset.testid = 'ce-status';
    said.textContent = statusText(entry);
    const out = [said];
    if (o.again)
      out.push(button('btn ce-again', 'Send again', 'ce-again', () => void open({ again: true })));
    if (o.anew)
      out.push(
        button('btn quiet ce-anew', 'Start anew', 'ce-anew', () => void open({ anew: true })),
      );
    return out;
  };
  const paint = () => {
    const env = shared.env(m.id);
    const o = offer(m, env);
    const key = o.show ? JSON.stringify([o, env.escalations]) : '';
    if (key === drawn) return;
    drawn = key;
    host.classList.toggle('ce-quiet', o.show && o.button && !o.strong);
    host.replaceChildren(...(o.show ? parts(o, env.escalations.at(-1)) : []));
  };
  const remove = shared.add({ turn: () => m, paint });
  return {
    update(next) {
      m = next;
      paint();
    },
    destroy() {
      remove();
      host.replaceChildren();
    },
  };
}

export function register(sdk) {
  const shared = store(sdk);
  sdk.points.contribute('concierge.turn_actions', {
    id: 'concierge-escalate',
    order: 80,
    applies: (turn) => turn.state !== 'running' && turn.engine !== 'agent',
    mount(el, ctx) {
      el.classList.add('ce-action');
      return footer(sdk, shared, el, ctx.turn);
    },
  });
}
