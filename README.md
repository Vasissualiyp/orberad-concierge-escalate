# orberad-concierge-escalate

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

A plugin for [Orberad](https://github.com/Vasissualiyp/orberad): hand what the
[concierge](https://github.com/Vasissualiyp/orberad-concierge) could not do to a coding agent, after you confirm it.

![The sheet: what failed, which agent gets it, your note, and the start of what will be sent](docs/screenshots/sheet.png)

## What it does

- Adds one button under each answer of the concierge: **Send to a coding agent**.
- A sheet shows exactly what would be sent (a message and two files) before anything leaves.
- One confirm: an agent in a checkout of your program gets the conversation and is asked to make the concierge able to
  do it next time: a new one, or an idle one that you pick.
- The button is strong under an answer that failed, and quiet under the others.

<img src="docs/screenshots/turns.png" width="40%" alt="The button under two answers: strong under the one that failed">

The pictures show made-up data, a scripted stand-in for the model and a stand-in agent ("Fake").

## What you need

- Orberad 1.19 or newer (below 2).
- The plugin [concierge](https://github.com/Vasissualiyp/orberad-concierge), 0.3 or newer (required).
- A checkout of the program on a machine of your inventory (normally a clone of the concierge or of Orberad).
- Optional: `git` on that machine, to offer an agent that is in a git worktree of the checkout.

## Install

1. Install [Orberad](https://github.com/Vasissualiyp/orberad).
2. Add the concierge first, then this plugin:

   ```sh
   orberad plugin add https://github.com/Vasissualiyp/orberad-concierge
   orberad plugin add https://github.com/Vasissualiyp/orberad-concierge-escalate
   ```

3. Name the checkout in `~/.config/orberad/config.toml`. Without it the plugin shows nothing.

   ```toml
   [[plugins.concierge-escalate.repos]]
   host = ""                    # a machine of your inventory; empty is this one
   path = "~/code/demo-project" # absolute, or ~/...
   ```

4. Restart the web server with `orberad web restart`.
5. Ask the concierge something (key `c`): a **Send to a coding agent** button stands under the answer.

**From a checkout** instead of `orberad plugin add`, name the directories in `config.toml`, then restart:

```toml
[plugins]
paths = ["/home/alice/src/orberad-concierge", "/home/alice/src/orberad-concierge-escalate"]
```

**Update, switch off, remove:**

```sh
orberad plugin update concierge-escalate
orberad plugin disable concierge-escalate       # and: orberad plugin enable concierge-escalate
orberad plugin remove concierge-escalate        # keeps its settings and state; --purge deletes them
orberad web restart                # after any of these
```

A directory named in `paths` cannot be removed with `remove`: take it out of the file. See
[Plugins](https://github.com/Vasissualiyp/orberad/blob/main/docs/plugins.md).

## Use it

1. Every finished turn has the button. It is strong when there is a sign of failure: the turn failed, it was answered
   without a model although model use is on, a tool failed, the concierge said it cannot do it, or there is no real
   answer. Otherwise it is quiet: it shows on hover or focus, and always on a touch screen.
2. The sheet asks for a dry run: what failed, how many turns go along (1 to 12, 6 by default), a new agent in a
   configured checkout or an idle one (see below), an optional note, and the exact message and files with their sizes
   and directory. Any change asks again. A new agent is chosen until you pick another.
3. One confirm, bound to that dry run. A new agent is started without a first message; `REQUEST.md` and `thread.md` are
   attached to it through core's uploads; then the message is sent. The turn shows "Sent to <agent>".

If the files or the message do not arrive, the turn says so and offers **Send again** (only the missing steps, the same
agent). When the server or the other machine went away in the middle of the send, the message may have arrived all the
same: the turn and the sheet say so, look at the agent first. If it is unclear whether an agent was started, nothing is
repeated: look at the agents list, and press **Start anew** if there is none. Nothing is retried by itself.

`orberad concierge-escalate` shows the same dry run on the command line (`--turn`, `--turns`, `--agent`, `--kind`,
`--model`, `--note`, `--json`). It never sends: sending is confirmed on the page.

### An agent that is already there

The sheet also lists up to 8 idle or done agents with no open question, newest first, each with its directory:

- agents that this plugin started earlier, while they are still in their checkout;
- on this machine, agents that **a person** started (from the web, by a click or a key) whose directory is in a
  configured checkout of this machine or in a git worktree of it. Symbolic links are followed: a directory that only
  looks as if it were inside does not count.

An agent started by an agent, from the command line or by another plugin is not offered, also not by its id. On another
machine only the plugin's own agents are offered. An agent you pick keeps its earlier conversation: the message is added
to it. All of this is checked again when you confirm. The files are written to the agent's own upload folder.

While the concierge itself runs as an agent, nothing is shown or sent: return to quick mode first.

## Settings

`[plugins.concierge-escalate]`:

| Name | Where it can be set | Default | What it does |
| --- | --- | --- | --- |
| `repos` | `config.toml` only | none (the plugin is off) | List of `{host, path}`: where an agent is started and where the files go. The first one is offered first. At most 8. |
| `per_day` | web or `config.toml` | 5 | How many conversations may be sent a day (UTC), 0 to 50. |
| `choices` | web or `config.toml` | none | List of `{kind, model, label}` to choose from. At most 12. Empty: core's default harness and its own default model. Models that core denies are not offered. |

## Privacy and security

A conversation with the concierge holds names of your agents, projects and tasks. Nothing leaves the plugin without your
confirm of a dry run that shows every byte. Questions and answers are redacted for secrets, stripped of control
characters, fenced, and go into the two files only; the message itself is fixed text with identifiers, sizes and your
note. The files go to the upload folder of the chosen agent on the machine you configured; core removes old uploads.
The plugin's own store keeps ids, agent references, states, counts and hashes, no text.

- Only a signed-in device of the owner gets anything from the routes, the dry run included. The confirm needs a person's
  click or key, is audited without text, is good for the one dry run it was shown, and is limited to two a minute, one
  at a time, and `per_day` a day. Viewers and agents get nothing; there is no MCP tool.
- A confirm is refused when the dry run it names is not what would be sent now, when its id was used, or when the chosen
  agent's state changed.
- "Already sent" and the daily count come from the plugin's own store. Which agents can be chosen comes from that store
  and, for agents that a person started, from core's record of who started them (`started_by`). An agent that carries
  this plugin's label, or a note on a turn, changes none of this. A process of your own account can write any record:
  nothing here protects against that.
- The browser names a checkout and a choice by number. It never names a machine or a directory.
- A note or message with `@name:id` references is refused, so that core adds no data to it.
- The agent is told not to push, merge or deploy. It is an ordinary agent: what it may do is what your harness and its
  permission settings allow.

## Limits / not verified yet

- On another machine the directory of the plugin's own agent is compared as that machine names it: symbolic links are
  not followed there.
- A new agent gets its message once its harness has reported a session. One that reports it only after a first message
  is "not ready" after 20 seconds; **Send again** then sends the message without that wait.
- No real model and no real coding agent were used in the tests: a script and a stand-in agent play them.

## Development

```
git clone https://github.com/Vasissualiyp/orberad-concierge-escalate orberad-concierge-escalate && cd orberad-concierge-escalate
python -m venv .venv
.venv/bin/pip install -e "<orberad checkout>[dev]" -e ".[dev]"
git clone https://github.com/Vasissualiyp/orberad-concierge ../orberad-concierge   # or set ORBERAD_CONCIERGE_TREE
.venv/bin/python -m pytest            # no PYTHONPATH needed
scripts/check fast                    # ruff, eslint, prettier, sizes, unit and JavaScript tests
scripts/check e2e                     # the browser tests (Playwright)
orberad plugin check .
```

Without the concierge's checkout the tests that need it are skipped and say why. The lint and JavaScript tests need Node.
`orberad plugin check` needs the concierge too: name its checkout in `[plugins] paths` of the `ORBERAD_HOME` it runs with.
No test starts a real model or a real agent: the concierge's scripted engine and core's fake agent stand in.

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
