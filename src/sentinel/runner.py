"""Wires one Service Bus batch (one landing-zone session) to one agent run."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from .agent import AgentResult, build_client, run_agent
from .azure_read import AzureReader
from .blobstore import AzureBlobStore, BlobStore
from .config import Settings
from .events import latest_per_finding, parse_message
from .memory import MemoryTool
from .prompts import build_user_message
from .tools import Toolbox

log = logging.getLogger(__name__)


@dataclass
class Dependencies:
    settings: Settings
    client: object
    reader: AzureReader
    memory_store: BlobStore
    diagnoses_store: BlobStore


def default_dependencies() -> Dependencies:
    from azure.identity import DefaultAzureCredential

    settings = Settings.from_env()
    # AZURE_CLIENT_ID selects the user-assigned managed identity.
    credential = DefaultAzureCredential()
    return Dependencies(
        settings=settings,
        client=build_client(settings.foundry_base_url, credential, settings.max_retries),
        reader=AzureReader(credential, settings.landing_zone_scope, settings.landing_zone_subscription),
        memory_store=AzureBlobStore(settings.storage_url, settings.memory_container, credential),
        diagnoses_store=AzureBlobStore(settings.storage_url, settings.diagnoses_container, credential),
    )


def handle_batch(bodies: list[bytes | str], session_id: str | None, deps: Dependencies | None = None) -> AgentResult | None:
    events = []
    for body in bodies:
        try:
            events.extend(parse_message(body))
        except (ValueError, UnicodeDecodeError):
            log.exception("Skipping a message that is not a JSON event")
    noncompliant = [e for e in events if e.compliance_state == "NonCompliant"]
    if not noncompliant:
        log.info("Session %s: %d message(s), no non-compliant finding", session_id, len(bodies))
        return None

    deps = deps or default_dependencies()
    # Idempotency: Service Bus redelivers a batch after a failure. Events that
    # already led to a diagnosis carry a marker and are skipped, so a retry
    # neither bills Claude again nor writes duplicate diagnoses.
    fresh = [
        e for e in noncompliant
        if not e.event_id or deps.diagnoses_store.read(f"events/{e.event_id}") is None
    ]
    findings = latest_per_finding(fresh)
    if not findings:
        log.info("Session %s: every non-compliant event was already diagnosed", session_id)
        return None

    run_id = uuid.uuid4().hex[:8]
    started = datetime.now(timezone.utc)
    toolbox = Toolbox(
        reader=deps.reader,
        memory=MemoryTool(deps.memory_store),
        diagnoses=deps.diagnoses_store,
        run_id=run_id,
    )
    log.info("Run %s: session=%s findings=%d", run_id, session_id, len(findings))

    # A Claude error left after the SDK's retries (rate limit, outage) must
    # not skip the bookkeeping below: findings already diagnosed in this run
    # are marked first, so the redelivery does not bill them again.
    failure: Exception | None = None
    try:
        result = run_agent(
            client=deps.client,
            model=deps.settings.claude_deployment,
            effort=deps.settings.agent_effort,
            toolbox=toolbox,
            user_message=build_user_message(findings, deps.settings.landing_zone_scope, run_id),
            max_turns=deps.settings.max_turns,
        )
    except Exception as exc:  # re-raised below, after the bookkeeping
        failure = exc
        result = AgentResult(f"error: {type(exc).__name__}", 0, "", {})

    # Run record: what came in, what the agent did, and which API answered
    # the policy-state query (the Reader / queryResults test).
    record = {
        "run_id": run_id,
        "session_id": session_id,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "findings": [f.as_dict() for f in findings],
        "stop_reason": result.stop_reason,
        "turns": result.turns,
        "usage": result.usage,
        "diagnoses": toolbox.written,
        "policy_states_source": deps.reader.policy_states_source,
        "summary": result.final_text,
        "error": repr(failure) if failure else None,
    }
    deps.diagnoses_store.write(f"runs/{started:%Y/%m/%d}/{run_id}.json", json.dumps(record, indent=2), "application/json")

    # Mark only the events whose finding got a diagnosis. A finding left
    # without one (refusal, max_turns, model skipped it) fails the batch:
    # Service Bus redelivers it, diagnosed events are skipped, and after
    # max_delivery_count the messages go to the dead-letter queue.
    for event in fresh:
        if event.event_id and event.key() in toolbox.diagnosed:
            deps.diagnoses_store.write(f"events/{event.event_id}", run_id)
    if failure is not None:
        log.error("Run %s failed after %d diagnosis(es): %r", run_id, len(toolbox.written), failure)
        raise failure
    missing = [f.resource_id for f in findings if f.key() not in toolbox.diagnosed]
    if missing:
        raise RuntimeError(f"Run {run_id} ({result.stop_reason}) left findings without a diagnosis: {missing}")
    log.info("Run %s done: stop=%s turns=%d usage=%s", run_id, result.stop_reason, result.turns, result.usage)
    return result
