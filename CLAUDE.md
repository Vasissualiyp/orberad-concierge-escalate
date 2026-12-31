# orberad-concierge-escalate

A plugin for orberad (`plugin.toml`, `src/orberad_concierge_escalate/`) that needs the plugin `concierge`. It uses
only documented interfaces of the two; it never edits them.

- Checks: `scripts/check fast` before every commit, `scripts/check e2e [files]` for the browser.
- `scripts/sizes` runs in `scripts/check fast`.
- Python modules at most 400 lines, JavaScript modules at most 400 (600 fails), functions at most 80.
- Text of agents, models and names is data: redacted and capped on the server, fenced in files, text nodes only in the
  page. Text of a conversation never goes into a prompt.
- A record's refs, origin or an empty `spawned_by` prove nothing: what was sent and how much today comes from the
  plugin's own store, written by a person's confirm. An agent is offered from that store, or because core says on a
  record of this machine that a person started it (`started_by`), with its directory, links followed, in a
  configured checkout. The program never picks it.
- A setting that reads, writes or runs something is `x-file-only` (`conf.py`), and a test shows the web refuses it.
- A run of a command takes its directory from the config file or from where core put an agent this plugin started.
- Examples use `alice`, `box1`, `demo-project`, `192.0.2.x` and `example.com`; no personal data anywhere.
- Tests never start a real model or a real agent. Tests with the concierge need its checkout (`concierge_tree.py`).
