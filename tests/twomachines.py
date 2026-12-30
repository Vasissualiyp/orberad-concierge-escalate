"""A server on box1 with the checkout on box2 (core's stand-in for two machines), and an ssh whose
other end can go away in the middle of a flow."""

from __future__ import annotations

import shlex
from pathlib import Path

from agentctl_core.testing import plugins, twohosts
from agentctl_core.testing.web import ServerProcess, pair

from concierge_tree import REPO, TREE
from realserver import CANNOT, Person, concierge_settings, write_config


def _cutting_ssh(root: Path, ssh: str) -> str:
    """An ssh that stops box2 answering at the first call whose command holds the text of the
    file ``cut``; with the text of ``lost`` box2 still does what it was told, and its answer is
    lost."""
    script = root / "cutting-ssh"
    down = shlex.quote(str(root / "down"))
    real = f'{shlex.quote(ssh)} "$@"'
    for name in ("cut", "lost"):
        (root / name).write_text("")
    script.write_text(
        "#!/bin/sh\n"
        f"cut=$(cat {shlex.quote(str(root / 'cut'))})\n"
        f"lost=$(cat {shlex.quote(str(root / 'lost'))})\n"
        "for last; do :; done\n"
        f'if [ -n "$cut" ]; then case "$last" in *"$cut"*) echo box2 > {down} ;; esac; fi\n'
        'if [ -n "$lost" ]; then case "$last" in *"$lost"*)\n'
        f"  {real} > /dev/null; echo box2 > {down}; exit 255 ;;\n"
        "esac; fi\n"
        f"exec {real}\n"
    )
    script.chmod(0o755)
    return str(script)


class Two(Person):
    def __init__(self, root: Path) -> None:
        self.two = twohosts.make(root / "two")
        self.project = self.two.homes["box2"] / "demo-project"
        self.project.mkdir()
        home = self.two.homes["box1"] / "actl"
        script, dump = root / "script.json", root / "dump.jsonl"
        script.write_text(f'[{{"text": "{CANNOT}"}}, {{"result": "", "cost": 0}}]')
        plugins.home_with([TREE, REPO], home)
        write_config(
            home,
            {
                "plugins.concierge": concierge_settings(script, dump),
                "plugins.concierge-escalate": {
                    "repos": [{"host": "box2", "path": str(self.project)}],
                    "choices": [{"kind": "fake", "model": "", "label": "Fake"}],
                },
            },
        )
        env = dict(self.two.env["box1"])
        env["ACTL_SSH_BIN"] = _cutting_ssh(self.two.root, env["ACTL_SSH_BIN"])
        self.cut, self.lost = self.two.root / "cut", self.two.root / "lost"
        self.env = env
        self.server = ServerProcess(env=env)
        self.owner = pair(self.server.url, self.server.pair_link)

    def restart(self, **env: str) -> None:
        port = self.server.port
        self.server.stop()
        self.server = ServerProcess(env={**self.env, **env}, port=port)

    def stop(self) -> None:
        self.server.stop()
        self.two.stop()

    def files(self, made: dict) -> str:
        """The files on box2 are byte for byte what was shown; returns the message with the
        batch's name."""
        uploads = self.project / ".actl" / "uploads"
        found = [p.parent for p in uploads.rglob("REQUEST.md") if made["id"] in p.read_text()]
        (batch,) = found
        for name, shown in made["files"].items():
            assert (batch / name).read_bytes() == shown["text"].encode()
        return made["prompt"].replace("<batch>", batch.name)
