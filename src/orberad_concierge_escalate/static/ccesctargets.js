// The sheet's choice of an agent, and the small DOM helpers it shares with ccesc.js.
import * as L from './ccesclogic.js';

export function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (name === 'text') node.textContent = value;
    else if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else if (value === false || value == null) continue;
    else node.setAttribute(name, value === true ? '' : String(value));
  }
  node.append(...children.flat().filter((c) => c != null && c !== false));
  return node;
}

export const testid = (name) => ({ 'data-testid': name });

function radio(label, checked, onchange) {
  const input = h('input', { type: 'radio', name: 'esc-target', 'aria-label': label });
  input.checked = checked;
  input.addEventListener('change', onchange);
  return input;
}

export function section(title, ...content) {
  return h('div', { class: 'esc-sec' }, h('div', { class: 'esc-h', text: title }), ...content);
}

const modelText = (a) => [a.kind, a.model].filter(Boolean).join(' ');

function repoControl(preview, sel, on) {
  const repos = preview?.repos || [];
  if (repos.length < 2) {
    const only = repos[0];
    const why = only && !only.up ? ` (${only.why})` : '';
    return h('span', {
      class: 'esc-muted esc-reponame',
      text: only ? only.label + why : '',
    });
  }
  const select = h(
    'select',
    { class: 'esc-repo', 'aria-label': 'Checkout', ...testid('esc-repo') },
    repos.map((r) =>
      h('option', {
        value: r.id,
        disabled: !r.up,
        text: r.up ? r.label : `${r.label} (${r.why})`,
      }),
    ),
  );
  select.value = String(sel.repo ?? repos[0].id);
  select.addEventListener('change', () => on.repo(Number(select.value)));
  return select;
}

export function newTarget(preview, sel, on) {
  const chosen = sel.mode === 'new';
  const models = h(
    'div',
    { class: 'esc-models', role: 'group', 'aria-label': 'Model' },
    (preview?.choices || []).map((c) => {
      const pressed = chosen && sel.choice === c.id;
      return h('button', {
        class: 'btn esc-model' + (pressed ? ' on' : ''),
        type: 'button',
        'aria-pressed': String(pressed),
        disabled: !chosen,
        ...testid('esc-choice-' + c.id),
        text: c.label,
        onclick: () => on.choice(c.id),
      });
    }),
  );
  return h(
    'div',
    { class: 'esc-target' + (chosen ? ' sel' : ''), ...testid('esc-target-new') },
    h(
      'label',
      { class: 'esc-pick' },
      radio('New agent', chosen, on.fresh),
      h('b', { text: 'New agent' }),
    ),
    h('div', { class: 'esc-sub' }, repoControl(preview, sel, on), models),
  );
}

export function agentTargets(preview, sel, on) {
  const rows = (preview?.agents || []).map((a) => {
    const chosen = sel.mode === 'reuse' && sel.agent === a.ref;
    return h(
      'label',
      {
        class: 'esc-target esc-pick' + (chosen ? ' sel' : ''),
        title: a.ref,
        ...testid('esc-agent-' + a.sid),
      },
      radio('Use ' + a.sid, chosen, () => on.agent(a)),
      h(
        'span',
        { class: 'esc-agenttext' },
        h('span', {
          class: 'esc-agentline',
          text: [`↻ ${a.sid}`, L.byLabel(a.by), L.idleLabel(a.idle_s), modelText(a), a.task]
            .filter(Boolean)
            .join(' · '),
        }),
        h('span', { class: 'esc-place', text: a.place }),
        chosen && h('span', { class: 'esc-goes', ...testid('esc-goes-on'), text: L.goesOnText }),
      ),
    );
  });
  if (rows.length) return rows;
  return [h('div', { class: 'esc-muted', text: 'No idle agent in the checkout' })];
}

export function againTarget(preview) {
  const target = preview?.target || {};
  const text = target.upload === false ? 'the message is' : 'the files and the message are';
  return h('div', {
    class: 'esc-target sel',
    ...testid('esc-target-again'),
    text: `The same agent, ${target.sid || ''}: only ${text} sent. The note of the first try is not kept, write it again if you need it.`,
  });
}
