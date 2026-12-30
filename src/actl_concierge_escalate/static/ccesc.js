// The escalation sheet: pick the turns, the agent and a note, see the exact prompt and files,
// confirm. Server text enters the DOM as text only. Pure rules: ccesclogic.js.
import * as L from './ccesclogic.js';
import { againTarget, agentTargets, h, newTarget, section, testid } from './ccesctargets.js';

const BASE = '/api/x/concierge-escalate';
const DEBOUNCE_MS = 400;

function fileBox(preview, name) {
  const file = preview.files[name] || {};
  return h(
    'div',
    { class: 'esc-file' },
    h(
      'div',
      { class: 'esc-filehead' },
      h('span', { class: 'esc-filename', text: name }),
      h('span', { text: L.sizeLabel(file.bytes) }),
    ),
    h('pre', { class: 'esc-pre', tabindex: '0', ...testid('esc-file-' + name), text: file.text }),
  );
}

/** The parts of the sheet that are painted again after every dry run. */
function frame(state, on) {
  const parts = {
    reasons: h('div', { class: 'esc-reasons', ...testid('esc-reasons') }),
    turns: h('span', { class: 'esc-turnsn', ...testid('esc-turns-n') }),
    targets: h('div', { class: 'esc-targets' }),
    what: h('div', { class: 'esc-whatbody' }),
    warn: h('div', { class: 'esc-warn', ...testid('esc-warn') }),
    blocked: h('div', { class: 'esc-blocked', role: 'alert', ...testid('esc-blocked') }),
    today: h('span', { class: 'esc-today', ...testid('esc-today') }),
  };
  const step = (by, name, label, glyph) =>
    h('button', {
      class: 'btn esc-step',
      type: 'button',
      'aria-label': label,
      ...testid(name),
      text: glyph,
      onclick: () => on.turns(by),
    });
  parts.minus = step(-1, 'esc-turns-minus', 'Fewer turns', '−');
  parts.plus = step(1, 'esc-turns-plus', 'More turns', '+');
  parts.note = h('textarea', {
    class: 'esc-note',
    rows: '3',
    maxlength: L.NOTE_MAX,
    ...testid('esc-note'),
    placeholder: 'Extra instruction for the agent',
    'aria-label': 'Note (optional)',
    oninput: () => on.note(parts.note.value),
  });
  parts.send = h('button', {
    class: 'btn primary esc-primary',
    type: 'button',
    ...testid('esc-send'),
    onclick: (event) => on.send(event.detail ? 'click' : 'key'),
  });
  const cancel = h('button', {
    class: 'btn esc-cancel',
    type: 'button',
    text: 'Cancel',
    ...testid('esc-cancel'),
    onclick: on.cancel,
  });
  parts.cancel = cancel;
  const turnsRow =
    state.sel.mode === 'again'
      ? null
      : section(
          'Turns',
          h('div', { class: 'esc-stepper', ...testid('esc-turns') }, [
            parts.minus,
            parts.turns,
            parts.plus,
          ]),
        );
  const details = h(
    'details',
    { class: 'esc-what', ...testid('esc-what'), open: matchMedia('(min-width: 1024px)').matches },
    h('summary', { text: 'What will be sent' }),
    parts.what,
  );
  parts.root = h(
    'div',
    { class: 'esc', ...testid('esc-sheet') },
    section('What failed', parts.reasons),
    turnsRow,
    section('Agent', parts.targets),
    section('Note (optional)', parts.note),
    details,
    h(
      'div',
      { class: 'esc-foot' },
      parts.warn, // in the foot that stays in view, beside the button they are about
      parts.blocked,
      parts.today,
      h('span', { class: 'esc-grow' }),
      cancel,
      parts.send,
    ),
  );
  return parts;
}

function paintWhat(box, preview, loading) {
  if (!preview) {
    box.replaceChildren(
      h('div', { class: 'esc-muted', text: loading ? 'Building the preview…' : '' }),
    );
    return;
  }
  box.replaceChildren(
    h('div', {
      class: 'esc-dir',
      text: preview.dir
        ? `Files go to ${preview.dir} (the batch name is set when they are sent)`
        : '',
    }),
    h('div', { class: 'esc-label', text: 'Message' }),
    h('pre', { class: 'esc-pre', tabindex: '0', ...testid('esc-prompt'), text: preview.prompt }),
    fileBox(preview, 'REQUEST.md'),
    fileBox(preview, 'thread.md'),
  );
}

function paint(parts, state, on) {
  const { preview, sel, loading, sending, error } = state;
  const reasons = preview?.reasons || [];
  const lines = preview?.reason_lines || [];
  parts.reasons.replaceChildren(
    ...reasons.map((code, i) =>
      h('span', { class: 'esc-chip', text: lines[i] || L.REASON_TEXT[code] || code }),
    ),
  );
  if (preview && !reasons.length)
    parts.reasons.append(h('span', { class: 'esc-muted', text: 'No sign of failure' }));
  parts.turns.textContent = String(sel.turns);
  parts.minus.disabled = sel.turns <= L.TURNS_MIN;
  parts.plus.disabled = sel.turns >= L.TURNS_MAX;
  parts.targets.replaceChildren(
    ...(sel.mode === 'again'
      ? [againTarget(preview)]
      : [newTarget(preview, sel, on), ...agentTargets(preview, sel, on)]),
  );
  paintWhat(parts.what, preview, loading);
  const warnings = preview?.warnings || [];
  parts.warn.replaceChildren(...warnings.map((w) => h('div', { text: '⚠ ' + w })));
  parts.warn.hidden = !warnings.length;
  parts.blocked.textContent = [error, preview?.blocked].filter(Boolean).join('. ');
  parts.blocked.hidden = !parts.blocked.textContent;
  parts.today.textContent = L.todayLine(preview?.today);
  parts.send.textContent = sending ? 'Sending…' : L.sendLabel(preview, sel);
  parts.send.disabled = !L.canSend(preview, sel, loading || sending);
}

/** What the dry run chose becomes the selection, so the confirm names exactly that. */
function adopt(sel, preview) {
  const target = preview.target || {};
  if (target.mode === 'new') {
    sel.repo = target.repo;
    sel.choice = target.choice;
  }
}

/** The toast for the answer of a confirm: (text, tone). */
const said = (r) =>
  r.status === 'sent' ? [`Sent to ${r.sid}`] : [L.statusText(r) || 'Not sent', 'error'];

/** Open the sheet for turn `turnId`. opts = {again, anew, done()}. */
export function open(sdk, turnId, opts = {}) {
  const state = {
    sel: {
      turn: turnId,
      turns: L.TURNS_DEFAULT,
      mode: opts.again ? 'again' : 'new',
      agent: null,
      repo: null,
      choice: null,
      note: '',
      anew: !!opts.anew,
    },
    preview: null,
    loading: true,
    sending: false,
    closed: false,
    error: '',
  };
  const { sel } = state;
  let seq = 0;
  let timer = null;
  let sheet = null;

  const change = (patch) => {
    Object.assign(sel, patch);
    void previewNow();
  };
  const on = {
    turns: (by) => change({ turns: L.clampTurns(sel.turns + by) }),
    fresh: () => change({ mode: 'new', agent: null }),
    agent: (a) => change({ mode: 'reuse', agent: a.ref }),
    repo: (id) => change({ mode: 'new', agent: null, repo: id, choice: null }),
    choice: (id) => change({ mode: 'new', agent: null, choice: id }),
    note: (text) => {
      sel.note = text;
      seq++; // an answer on the way is for the old note
      state.loading = true;
      parts.send.disabled = true;
      clearTimeout(timer);
      timer = setTimeout(() => void previewNow(), DEBOUNCE_MS);
    },
    cancel: () => sheet.close(),
    send: (via) => void send(via),
  };
  const parts = frame(state, on);
  const repaint = () => paint(parts, state, on);

  /** `error`: what the last confirm said; it stays beside the new dry run. */
  async function previewNow(error = '') {
    clearTimeout(timer);
    const n = ++seq;
    state.loading = true;
    state.error = error;
    repaint();
    let answer;
    try {
      answer = await sdk.api.post(`${BASE}/preview`, L.body(sel));
    } catch (e) {
      if (n !== seq) return;
      Object.assign(state, { loading: false, preview: null, error: e.message || 'No preview' });
      repaint();
      return;
    }
    if (n !== seq) return;
    adopt(sel, answer);
    answer._sel = { ...sel };
    Object.assign(state, { loading: false, preview: answer });
    repaint();
  }

  async function send(via) {
    if (!L.canSend(state.preview, sel, state.loading || state.sending)) return;
    state.sending = true;
    state.error = '';
    repaint();
    try {
      const result = await sdk.api.post(`${BASE}/confirm`, L.body(sel, state.preview, true), {
        via,
      });
      state.sending = false;
      sheet.close();
      const [text, tone] = said(result);
      sdk.ui.toast(text, tone ? { tone } : {});
      opts.done?.();
    } catch (e) {
      state.sending = false;
      opts.done?.();
      if (state.closed) {
        sdk.ui.toast(e.message || 'Not sent', { tone: 'error' });
      } else if (!e.status) {
        // no answer in time: the server may still be at it, so nothing is offered to press again
        sheet.close();
        sdk.ui.toast(L.lateText, { tone: 'error' });
      } else if (e.code === 'stale') {
        await previewNow(L.staleText); // in the sheet: a toast would lie behind it
      } else {
        await previewNow(e.message || 'Not sent'); // a confirm is good for one press
      }
    }
  }

  parts.root.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      void send('key');
    }
  });
  sheet = sdk.ui.sheet('Send to a coding agent', parts.root, {
    wide: true,
    onClose: () => {
      state.closed = true;
      clearTimeout(timer);
      seq++;
    },
  });
  // the sheet focuses the note: a phone must not open its keyboard over the dry run
  parts.cancel.focus();
  void previewNow();
  return sheet;
}
