"""The manifest, the contract and what boot does not do."""

from __future__ import annotations

import tomllib

from agentctl_core.kernel import config
from agentctl_core.kernel.lazy import lazy
from agentctl_core.kernel.paths import Paths
from agentctl_core.plugins import loader
from agentctl_core.testing import plugins

from actl_concierge_escalate import __version__, conf, contributor, routes
from concierge_tree import REPO, TREE, needs_concierge

MANIFEST = tomllib.loads((REPO / "plugin.toml").read_text(encoding="utf-8"))


def test_the_manifest() -> None:
    assert MANIFEST["id"] == contributor.id == "concierge-escalate"
    assert MANIFEST["version"] == __version__
    assert MANIFEST["requires"] == {"core": ">=1.13,<2", "concierge": ">=0.2"}
    assert contributor.requires == ("concierge",)


def test_where_files_go_is_read_from_the_config_file_only() -> None:
    (schema,) = conf.schemas()
    marked = {n for n, rule in schema.schema["properties"].items() if rule.get("x-file-only")}
    assert marked == {"repos"}
    assert schema.schema["properties"]["repos"]["default"] == []
    assert schema.schema["properties"]["per_day"]["default"] == 5
    assert schema.schema["properties"]["choices"]["default"] == []


def test_the_confirm_route_needs_a_person() -> None:
    policies = {path.rsplit("/", 1)[1]: policy for _, path, _, policy in routes.ROUTES}
    assert {p.role for p in policies.values()} == {"owner"}
    assert policies["confirm"].human and policies["confirm"].audit
    assert policies["confirm"].audit_text is False
    for _, _, target, _ in routes.ROUTES:
        assert callable(lazy(target))


@needs_concierge
def test_contract_with_the_concierge(tmp_path) -> None:
    booted = plugins.boot_with([TREE, REPO])
    bad = [f"{e.id} {e.status}: {e.reason}" for e in booted.report if e.status != "ok"]
    assert bad == []
    assert any(e.owner == "concierge-escalate" for e in booted.report)
    state = booted.paths.plugin_state_dir / "concierge-escalate"
    assert not state.exists() or not list(state.iterdir())  # boot writes nothing


def test_without_the_concierge_it_is_blocked_with_a_reason() -> None:
    home = plugins.home_with(REPO)
    paths = Paths.from_env({"ACTL_HOME": str(home)})
    (found,) = loader.discover(paths, config.load(paths))
    assert found.state == "blocked" and "requires concierge >=0.2" in found.reason
