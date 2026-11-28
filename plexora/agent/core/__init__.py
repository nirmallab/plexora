"""Core's own capabilities: what every project has, whatever plugins are installed."""

from __future__ import annotations


def core_capabilities() -> list:
    from plexora.agent.core import image, jobs, operations, project, table

    capabilities = []
    for module in (project, image, table, operations, jobs):
        capabilities.extend(module.capabilities())
    # Added by later modules when they exist in this build.
    for name in ("plexora.agent.core.scene", "plexora.agent.core.visual",
                 "plexora.agent.core.volume", "plexora.agent.core.volume_analysis",
                 "plexora.agent.core.cells", "plexora.agent.core.surface",
                 "plexora.agent.core.viewer", "plexora.agent.core.tutorials",
                 "plexora.agent.core.selection", "plexora.agent.core.bridge",
                 # The Plexora AI conversation and in-app runs (plexora/ai/harness), absent from a
                 # build that ships without the harness. Pro, entitlement `ai` / `ai:chat`.
                 "plexora.ai.harness.chat_capabilities", "plexora.ai.harness.capabilities"):
        try:
            module = __import__(name, fromlist=["capabilities"])
        except ImportError:
            continue
        capabilities.extend(module.capabilities())
    return capabilities
