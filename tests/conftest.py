"""Every test has a temporary ACTL_HOME (core's isolation plugin)."""

pytest_plugins = ["agentctl_core.testing.isolation"]
