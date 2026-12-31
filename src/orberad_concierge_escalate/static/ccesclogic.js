// Pure rules of the escalation button and sheet. No DOM, no imports.
export const TURNS_DEFAULT = 6;
export const TURNS_MIN = 1;
export const TURNS_MAX = 12;
export const NOTE_MAX = 1000;
export const REASON_TEXT = {
  failed: 'The turn failed',
  offline: 'Offline answer',
  tool_error: 'A tool failed',
  says_cannot: 'It said it cannot',
  no_answer: 'No answer',
};
const ERROR_TEXT = {
  not_ready: 'the agent was not ready yet',
  interrupted: 'the server stopped meanwhile',
  host_down: 'its machine did not answer',
  dead: 'the agent ended',
  busy: 'the agent was busy',
  stale: 'the agent changed state',
};

/** The newest entry of `escalations` for one turn id, else null. */
export function escalationFor(turnId, escalations) {
  if (!Array.isArray(escalations)) return null;
  for (let i = escalations.length - 1; i >= 0; i--) {
    const found = escalations[i];
    if (found && found.turn === turnId) return found;
  }
  return null;
}

/**
 * What the footer of a turn shows. `env` = {on, promoted, reasons, escalations}: the last two are
 * what the server says of this turn (its signs of failure and the own record of what was sent).
 * @returns {{show: boolean, button: boolean, strong: boolean, label: string, title: string,
 *   status: string, ref: string, sid: string, again: boolean, anew: boolean}}
 */
export function offer(m, env = {}) {
  const show = !!(env.on && !env.promoted && m && m.state !== 'running' && m.engine !== 'agent');
  const entry = escalationFor(m && m.id, env.escalations);
  const status = entry ? entry.status : '';
  const button = show && !entry;
  return {
    show,
    button,
    strong: button && Array.isArray(env.reasons) && env.reasons.length > 0,
    label: 'Send to a coding agent',
    title: 'Send this conversation to a coding agent so the concierge can do this next time',
    status,
    ref: (entry && entry.ref) || '',
    sid: (entry && entry.sid) || '',
    again: status === 'started',
    anew: status === 'started' || status === 'unclear',
  };
}

/** The line under a turn for an escalation that is not simply "sent". */
export function statusText(entry) {
  if (!entry) return '';
  if (entry.status === 'starting' || entry.status === 'sending') return 'Sending…';
  if (entry.status === 'unclear') return 'Unclear: look at the agents list';
  if (entry.status === 'started') {
    const why = ERROR_TEXT[entry.error];
    const who = entry.sid || 'an agent';
    if (entry.maybe) return `The message to ${who} may have arrived: look at the agent`;
    const what = `the files/message did not reach ${entry.mode === 'reuse' ? who : 'it'}`;
    const lead = entry.mode === 'reuse' ? 'Not sent: ' : `Started ${who}, but `;
    return `${lead}${what}${why ? ` (${why})` : ''}`;
  }
  return '';
}

/** An integer in TURNS_MIN..TURNS_MAX; no number -> TURNS_DEFAULT. */
export const clampTurns = (n) => {
  if (n == null || n === '') return TURNS_DEFAULT;
  const v = Number(n);
  if (!Number.isFinite(v)) return TURNS_DEFAULT;
  return Math.min(TURNS_MAX, Math.max(TURNS_MIN, Math.trunc(v)));
};

/**
 * The request body for preview (confirm=false) or confirm (confirm=true, needs the preview).
 * sel = {turn, turns, mode: 'new'|'reuse'|'again', agent, repo, choice, note, anew}. A checkout
 * and a choice are numbers: the browser never names a machine or a directory.
 */
export function body(sel, preview = null, confirm = false) {
  const s = sel || {};
  const out = { turn: s.turn, turns: clampTurns(s.turns) };
  if (s.mode === 'reuse') {
    if (s.agent) out.agent = s.agent;
  } else if (s.mode === 'again') {
    out.again = true;
  } else {
    if (s.repo != null) out.repo = s.repo;
    if (s.choice != null) out.choice = s.choice;
  }
  if (s.anew) out.anew = true;
  const note = s.note == null ? '' : String(s.note).trim();
  if (note) out.note = note;
  if (confirm && preview) {
    out.id = preview.id;
    out.digest = preview.digest;
    out.confirm = true;
    if (preview.target && preview.target.state_since) out.expect_since = preview.target.state_since;
  }
  return out;
}

/** 'Send to new agent' | 'Send to <sid>' | 'Send again to <sid>'; blocked: 'Cannot send'. */
export function sendLabel(preview, sel) {
  if (preview && preview.blocked) return 'Cannot send';
  const target = (preview && preview.target) || {};
  const mode = (sel && sel.mode) || target.mode;
  if (mode === 'reuse' || mode === 'again') {
    const sid = target.sid || 'agent';
    return mode === 'again' ? `Send again to ${sid}` : `Send to ${sid}`;
  }
  return 'Send to new agent';
}

const SEL_FIELDS = ['turn', 'turns', 'mode', 'agent', 'repo', 'choice', 'note', 'anew'];
const selVal = (o, k) => {
  const v = o ? o[k] : null;
  if (v == null || v === false) return '';
  if (k === 'turns') return String(clampTurns(v));
  return String(v);
};

/** True when the primary button may be pressed: the newest dry run is shown and allows it. */
export function canSend(preview, sel, loading) {
  if (loading || !preview || !sel || preview.blocked) return false;
  const made = preview._sel;
  if (!made) return false;
  return SEL_FIELDS.every((k) => selVal(made, k) === selVal(sel, k));
}

/** A size in B, KB or MB. */
export const sizeLabel = (bytes) => {
  const n = Number(bytes) || 0;
  if (n < 1024) return Math.round(n) + ' B';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1048576).toFixed(1) + ' MB';
};

/** How long, in min, h or d; nothing or negative -> 'idle'. */
export const idleLabel = (s) => {
  if (s == null || s === '') return 'idle';
  const n = Number(s);
  if (!Number.isFinite(n) || n < 0) return 'idle';
  if (n < 3600) return 'idle ' + Math.floor(n / 60) + ' min';
  if (n < 86400) return 'idle ' + Math.floor(n / 3600) + ' h';
  return 'idle ' + Math.floor(n / 86400) + ' d';
};

/** Why an agent is offered: a person started it, or this button did. */
export const byLabel = (by) =>
  by === 'person' ? 'started by a person' : 'from an earlier request';

export const goesOnText = 'Its earlier conversation goes on: the message is added to it';

export const todayLine = (t) =>
  t && t.n != null && t.cap != null ? `${t.n} of ${t.cap} today` : '';
export const lateText = 'No answer yet: the turn shows what became of it';
export const staleText = 'The conversation or the agent changed: review it again';
