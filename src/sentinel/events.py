"""Parse Azure Policy state events delivered by Event Grid to Service Bus."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

POLICY_EVENT_TYPES = {
    "Microsoft.PolicyInsights.PolicyStateCreated",
    "Microsoft.PolicyInsights.PolicyStateChanged",
}


def finding_key(resource_id: str, policy_assignment_id: str) -> tuple[str, str]:
    """One finding = one resource and one assignment, compared case-insensitively."""
    return (resource_id.rstrip("/").lower(), policy_assignment_id.rstrip("/").lower())


@dataclass(frozen=True)
class PolicyEvent:
    event_id: str
    event_type: str
    resource_id: str
    compliance_state: str
    policy_assignment_id: str
    policy_definition_id: str
    policy_definition_reference_id: str
    compliance_reason_code: str
    subscription_id: str
    timestamp: str

    def key(self) -> tuple[str, str]:
        return finding_key(self.resource_id, self.policy_assignment_id)

    def as_dict(self) -> dict:
        return asdict(self)


def _events_in(body: bytes | str) -> list[dict]:
    text = body.decode("utf-8") if isinstance(body, bytes) else body
    payload = json.loads(text)
    if isinstance(payload, dict):
        return [payload]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def parse_message(body: bytes | str) -> list[PolicyEvent]:
    """Return the policy events in one Service Bus message body.

    Unknown event types are skipped: Event Grid docs advise not to assume that
    every event is of an expected type."""
    events = []
    for raw in _events_in(body):
        if raw.get("eventType") not in POLICY_EVENT_TYPES:
            continue
        data = raw.get("data") or {}
        events.append(
            PolicyEvent(
                event_id=str(raw.get("id", "")),
                event_type=str(raw.get("eventType", "")),
                resource_id=str(raw.get("subject", "")),
                compliance_state=str(data.get("complianceState", "")),
                policy_assignment_id=str(data.get("policyAssignmentId", "")),
                policy_definition_id=str(data.get("policyDefinitionId", "")),
                policy_definition_reference_id=str(data.get("policyDefinitionReferenceId", "")),
                compliance_reason_code=str(data.get("complianceReasonCode", "")),
                subscription_id=str(data.get("subscriptionId", "")),
                # data.timestamp is the evaluation time: use it for ordering.
                timestamp=str(data.get("timestamp", raw.get("eventTime", ""))),
            )
        )
    return events


def latest_per_finding(events: list[PolicyEvent]) -> list[PolicyEvent]:
    """Keep the most recent event for each (resource, assignment) pair."""
    latest: dict[tuple[str, str], PolicyEvent] = {}
    for event in events:
        current = latest.get(event.key())
        if current is None or event.timestamp > current.timestamp:
            latest[event.key()] = event
    return sorted(latest.values(), key=lambda e: e.timestamp)
