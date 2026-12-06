from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    foundry_base_url: str
    claude_deployment: str
    agent_effort: str
    storage_url: str
    memory_container: str
    diagnoses_container: str
    landing_zone_scope: str
    landing_zone_subscription: str
    max_turns: int = 20
    max_retries: int = 6

    @classmethod
    def from_env(cls) -> "Settings":
        def required(name: str) -> str:
            value = os.environ.get(name, "").strip()
            if not value:
                raise RuntimeError(f"Missing app setting {name}")
            return value

        return cls(
            foundry_base_url=required("FOUNDRY_BASE_URL"),
            claude_deployment=required("CLAUDE_DEPLOYMENT"),
            agent_effort=os.environ.get("AGENT_EFFORT", "medium"),
            storage_url=required("SENTINEL_STORAGE_URL"),
            memory_container=required("MEMORY_CONTAINER"),
            diagnoses_container=required("DIAGNOSES_CONTAINER"),
            landing_zone_scope=required("LANDING_ZONE_SCOPE"),
            landing_zone_subscription=required("LANDING_ZONE_SUBSCRIPTION"),
            max_turns=int(os.environ.get("AGENT_MAX_TURNS", "20")),
            max_retries=int(os.environ.get("CLAUDE_MAX_RETRIES", "6")),
        )
