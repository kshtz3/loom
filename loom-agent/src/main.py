"""Sandbox entrypoint: read settings, install stop handlers, run the agent loop, exit with its code."""
from __future__ import annotations

import logging
import signal
import sys

from loom_common.logging_setup import configure_logging

from config import ConfigError, Settings
from gateway_client import GatewayClient
from loop import AgentLoop
from mcp_client import McpClient
from runtime.http import make_traceparent
from runtime.stop import EXIT_CONFIG_INVALID, StopFlag


def build_loop(settings: Settings, stop: StopFlag) -> AgentLoop:
    traceparent = make_traceparent(settings.traceparent or None)
    mcp = McpClient(settings.mcp_url, settings.session_token, settings.request_timeout, traceparent=traceparent)
    gateway = GatewayClient(settings.gateway_url, settings.session_token, settings.model_role,
                            settings.request_timeout, traceparent=traceparent)
    return AgentLoop(settings, mcp, gateway, stop)


def main() -> int:
    configure_logging("loom-agent")
    try:
        settings = Settings.from_env()
    except ConfigError as err:
        logging.getLogger("loom_agent").error("refusing to start: %s", err)
        return EXIT_CONFIG_INVALID
    stop = StopFlag()
    try:
        loop = build_loop(settings, stop)
    except ValueError as err:
        logging.getLogger("loom_agent").error("refusing to start: %s", err)
        return EXIT_CONFIG_INVALID
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set("container stop signal"))
    return loop.run()


if __name__ == "__main__":
    sys.exit(main())
