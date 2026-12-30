import test from 'node:test';
import assert from 'node:assert/strict';
import * as L from '../../src/orberad_concierge_escalate/static/ccesclogic.js';

const turn = (extra = {}) => ({ id: 'ct-1', state: 'done', engine: 'claude', ...extra });
const env = (extra = {}) => ({
  on: true,
  promoted: false,
  reasons: [],
  escalations: [],
  ...extra,
});
const selNew = (extra = {}) => ({
  turn: 'ct-1',
  turns: 6,
  mode: 'new',
  agent: null,
  repo: 0,
  choice: 1,
  note: '',
  anew: false,
  ...extra,
});
const previewNew = (extra = {}) => ({
  id: 'ce-300317-174640-0a1b',
  digest: '0123456789abcdef',
  blocked: null,
  target: { mode: 'new', repo: 0, choice: 1 },
  ...extra,
});
const previewReuse = (extra = {}) =>
  previewNew({
    target: {
      mode: 'reuse',
      ref: 'box1/claude-700001',
      sid: '700001',
      state_since: '2030-03-17T17:30:00+00:00',
    },
    ...extra,
  });
const sent = (extra = {}) => ({
  turn: 'ct-1',
  status: 'sent',
  ref: 'box1/claude-700001',
  sid: '700001',
  ...extra,
});

test('no button before the turn ends, while the chat is an agent or with the plugin off', () => {
  assert.equal(L.offer(turn(), env({ on: false })).show, false);
  assert.equal(L.offer(turn(), env({ promoted: true })).show, false);
  assert.equal(L.offer(turn({ state: 'running' }), env()).show, false);
  assert.equal(L.offer(turn({ engine: 'agent' }), env()).show, false);
  const found = L.offer(turn(), env());
  assert.equal(found.button, true);
  assert.equal(found.strong, false);
  assert.equal(found.label, 'Send to a coding agent');
  for (const state of ['done', 'failed', 'stopped'])
    assert.equal(L.offer(turn({ state }), env()).button, true, state);
  assert.equal(L.offer(turn({ engine: 'offline' }), env()).show, true);
});

test('the button stands out only where something went wrong and nothing went yet', () => {
  assert.equal(L.offer(turn(), env({ reasons: ['failed'] })).strong, true);
  assert.equal(L.offer(turn(), env({ reasons: ['offline', 'no_answer'] })).strong, true);
  assert.equal(L.offer(turn(), env({ reasons: ['failed'], on: false })).strong, false);
  const found = L.offer(turn(), env({ reasons: ['failed'], escalations: [sent()] }));
  assert.equal(found.button, false);
  assert.equal(found.strong, false);
  assert.equal(found.status, 'sent');
  assert.equal(found.sid, '700001');
});

test('a half-done delivery and a start of unknown outcome get their own buttons', () => {
  const started = L.offer(turn(), env({ escalations: [sent({ status: 'started' })] }));
  assert.deepEqual([started.again, started.anew, started.button], [true, true, false]);
  const unclear = L.offer(turn(), env({ escalations: [sent({ status: 'unclear', sid: null })] }));
  assert.deepEqual([unclear.again, unclear.anew, unclear.button], [false, true, false]);
  assert.equal(L.statusText({ status: 'unclear' }), 'Unclear: look at the agents list');
  assert.equal(
    L.statusText({ status: 'started', sid: '700001', error: 'not_ready' }),
    'Started 700001, but the files/message did not reach it (the agent was not ready yet)',
  );
  assert.equal(
    L.statusText({ status: 'started', mode: 'reuse', sid: '700001', error: 'stale' }),
    'Not sent: the files/message did not reach 700001 (the agent changed state)',
  );
  assert.equal(
    L.statusText({ status: 'started', sid: '700001', error: 'interrupted', maybe: true }),
    'The message to 700001 may have arrived: look at the agent',
  );
  assert.equal(L.statusText({ status: 'sending' }), 'Sending…');
  assert.equal(L.statusText(null), '');
});

test('of several records of one turn the last one is shown', () => {
  const old = { id: 'a', turn: 'ct-1' };
  const mid = { id: 'b', turn: 'ct-2' };
  const newest = { id: 'c', turn: 'ct-1' };
  assert.equal(L.escalationFor('ct-1', [old, mid, newest]), newest);
  assert.equal(L.escalationFor('ct-2', [old, mid, newest]), mid);
  assert.equal(L.escalationFor('ct-3', [old, mid, newest]), null);
  assert.equal(L.escalationFor('ct-1', []), null);
  assert.equal(L.escalationFor('ct-1', null), null);
});

test('the number of turns stays between one and twelve', () => {
  const cases = [
    [0, 1],
    [-3, 1],
    [99, 12],
    ['x', 6],
    [undefined, 6],
    [null, 6],
    [NaN, 6],
    [1, 1],
    ['7', 7],
    [12, 12],
  ];
  for (const [given, want] of cases) assert.equal(L.clampTurns(given), want, String(given));
});

test('a request names places by number and leaves a blank note out', () => {
  assert.deepEqual(L.body(selNew()), { turn: 'ct-1', turns: 6, repo: 0, choice: 1 });
  assert.deepEqual(L.body(selNew({ note: '  ' })), L.body(selNew()));
  assert.equal(L.body(selNew({ note: ' mind the date picker ' })).note, 'mind the date picker');
  const reuse = selNew({ turns: 99, mode: 'reuse', agent: 'box1/claude-700001' });
  assert.deepEqual(L.body(reuse), { turn: 'ct-1', turns: 12, agent: 'box1/claude-700001' });
  assert.deepEqual(L.body(selNew({ mode: 'again' })), { turn: 'ct-1', turns: 6, again: true });
  assert.equal(L.body(selNew({ anew: true })).anew, true);
});

test('the confirm carries the dry run it was shown and the state of a running agent', () => {
  const made = previewNew();
  assert.deepEqual(L.body(selNew(), made, true), {
    turn: 'ct-1',
    turns: 6,
    repo: 0,
    choice: 1,
    id: made.id,
    digest: made.digest,
    confirm: true,
  });
  const reuse = selNew({ mode: 'reuse', agent: 'box1/claude-700001' });
  assert.equal(L.body(reuse, previewReuse(), true).expect_since, '2030-03-17T17:30:00+00:00');
});

test('the send button waits for a dry run of exactly what is selected', () => {
  const sel = selNew();
  const made = { ...previewNew(), _sel: { ...sel } };
  assert.equal(L.canSend(made, sel, false), true);
  assert.equal(L.canSend(made, sel, true), false);
  assert.equal(L.canSend({ ...made, blocked: 'already sent' }, sel, false), false);
  assert.equal(L.canSend(null, sel, false), false);
  assert.equal(L.canSend(previewNew(), sel, false), false, 'no dry run for this selection');
  const changes = [
    ['turn', 'ct-2'],
    ['turns', 7],
    ['mode', 'reuse'],
    ['agent', 'box1/x'],
    ['repo', 1],
    ['choice', 2],
    ['note', 'extra'],
    ['anew', true],
  ];
  for (const [name, value] of changes)
    assert.equal(L.canSend(made, { ...sel, [name]: value }, false), false, name);
});

test('the send button says who will get it', () => {
  assert.equal(L.sendLabel(previewNew(), selNew()), 'Send to new agent');
  assert.equal(L.sendLabel(previewReuse(), selNew({ mode: 'reuse' })), 'Send to 700001');
  assert.equal(L.sendLabel(previewReuse(), selNew({ mode: 'again' })), 'Send again to 700001');
  assert.equal(L.sendLabel(previewNew({ blocked: 'no' }), selNew()), 'Cannot send');
  assert.equal(L.sendLabel(null, selNew()), 'Send to new agent');
});

test('sizes, waiting times and the daily count in words', () => {
  assert.equal(L.sizeLabel(640), '640 B');
  assert.equal(L.sizeLabel(1024), '1.0 KB');
  assert.equal(L.sizeLabel(3145728), '3.0 MB');
  assert.equal(L.idleLabel(420), 'idle 7 min');
  assert.equal(L.idleLabel(18000), 'idle 5 h');
  assert.equal(L.idleLabel(345600), 'idle 4 d');
  assert.equal(L.idleLabel(null), 'idle');
  assert.equal(L.idleLabel(-5), 'idle');
  assert.equal(L.todayLine({ n: 3, cap: 8 }), '3 of 8 today');
  assert.equal(L.todayLine(null), '');
});

test('the signs, the limits and what a changed dry run says', () => {
  assert.deepEqual(Object.keys(L.REASON_TEXT), [
    'failed',
    'offline',
    'tool_error',
    'says_cannot',
    'no_answer',
  ]);
  assert.deepEqual([L.TURNS_DEFAULT, L.TURNS_MIN, L.TURNS_MAX, L.NOTE_MAX], [6, 1, 12, 1000]);
  assert.equal(L.staleText, 'The conversation or the agent changed: review it again');
});
