"""The agent's tools. All of them read; the only writes go to the sentinel's
own storage (memory and diagnoses), never to the landing zone."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .azure_read import ArmError, AzureReader, ScopeError
from .blobstore import BlobStore
from .events import finding_key
from .memory import MemoryTool, ToolOutcome

log = logging.getLogger(__name__)

MAX_TOOL_RESULT_CHARS = 20_000

MEMORY_TOOL = {"type": "memory_20250818", "name": "memory"}

READ_TOOLS = [
    {
        "name": "get_resource",
        "description": (
            "Read the current configuration of one Azure resource in the watched landing zone "
            "(type, location, SKU, tags, properties) from Azure Resource Graph. Read-only."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "resource_id": {"type": "string", "description": "Full Azure resource ID."}
            },
            "required": ["resource_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_resource_changes",
        "description": (
            "Who created or changed one resource in the watched landing zone, when, with which "
            "client (portal, CLI, Terraform), and which properties changed, from Azure Resource "
            "Graph change history. Read-only."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "resource_id": {"type": "string", "description": "Full Azure resource ID."}
            },
            "required": ["resource_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_policy_states",
        "description": (
            "List the latest Azure Policy compliance states for one resource in the watched "
            "landing zone: every assignment that evaluated it, with its compliance state. Read-only."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "resource_id": {"type": "string", "description": "Full Azure resource ID."}
            },
            "required": ["resource_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_policy_assignment",
        "description": (
            "Read an Azure Policy assignment (display name, description, parameters, "
            "non-compliance message) and, when readable, its policy definition rule. Read-only."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "assignment_id": {"type": "string", "description": "Full policy assignment ID."}
            },
            "required": ["assignment_id"],
            "additionalProperties": False,
        },
    },
]

WRITE_DIAGNOSIS_TOOL = {
    "name": "write_diagnosis",
    "description": (
        "Record the diagnosis for one finding (one resource and one policy assignment) in the "
        "sentinel's diagnosis store, where operators read it. Call it exactly once per finding. "
        "This does not change anything in Azure."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "resource_id": {"type": "string"},
            "policy_assignment_id": {"type": "string"},
            "title": {"type": "string", "description": "One line, for example 'Anonymous blob access allowed on stlzsdemo'."},
            "severity": {"type": "string", "enum": ["low", "medium", "high", "critical"]},
            "problem": {"type": "string", "description": "What is non-compliant, grounded in the tool results."},
            "origin": {
                "type": "string",
                "description": "Who made the change, when and through which client, from get_resource_changes, or why it is unknown.",
            },
            "risk": {"type": "string", "description": "Why it matters, for whom, and how likely the harm is."},
            "remediation": {"type": "string", "description": "Proposed fix for a human operator, with side effects and how to verify it."},
            "remediation_commands": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Exact commands (Azure CLI) or Terraform snippets an operator could apply.",
            },
            "assumptions": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Statements inferred rather than read from Azure, and tool failures.",
            },
            "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        },
        "required": [
            "resource_id",
            "policy_assignment_id",
            "title",
            "severity",
            "problem",
            "origin",
            "risk",
            "remediation",
            "remediation_commands",
            "assumptions",
            "confidence",
        ],
        "additionalProperties": False,
    },
}

ALL_TOOLS = [*READ_TOOLS, WRITE_DIAGNOSIS_TOOL, MEMORY_TOOL]


# Remediation commands are generated from resource data that anyone who can
# edit the resource controls (names, tags, properties). Anything that is not
# one plain `az` command on one line is flagged: no shell metacharacters, no
# newline, no `@file` (az reads a local file into the argument), no `$`, no
# backtick. Plain az commands are also flagged when they read secrets, change
# RBAC, call arbitrary ARM endpoints or re-open access. A hint for the
# operator, not a sandbox: every command still needs review.
_PLAIN_AZ = re.compile(r"az [A-Za-z0-9 _./:=,'\"\-]+")
_RISKY_AZ = re.compile(
    r"role\s+assignment|\baz\s+rest\b|\baz\s+ad\b|keys\s+list|show-connection-string|generate-sas"
    r"|credential|secret|allow-?blob-?public-?access\W*true|public-?network-?access\W*enabled"
    r"|default-?action\W*allow",
    re.IGNORECASE,
)

REVIEW_WARNING = (
    "Review before running: generated from resource data that anyone who can edit the resource controls."
)


def flag_commands(commands: list[str]) -> list[str]:
    return [c for c in commands if not _PLAIN_AZ.fullmatch(c) or _RISKY_AZ.search(c)]


def _fence(text: str) -> str:
    """A code fence longer than any backtick run in the text, so the text cannot close it."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-")[:60] or "resource"


def _to_markdown(d: dict, run_id: str, written_at: str) -> str:
    flagged = set(flag_commands(d["remediation_commands"]))
    commands = "\n".join(
        f"# FLAGGED: review this line\n{c}" if c in flagged else c for c in d["remediation_commands"]
    ) or "(none)"
    assumptions = "\n".join(f"- {a}" for a in d["assumptions"]) or "- none"
    fence = _fence(commands)
    return (
        f"# {d['title']}\n\n"
        f"- Severity: **{d['severity']}** (confidence: {d['confidence']})\n"
        f"- Resource: `{d['resource_id']}`\n"
        f"- Policy assignment: `{d['policy_assignment_id']}`\n"
        f"- Run: `{run_id}`, written {written_at}\n\n"
        f"## Problem\n\n{d['problem']}\n\n"
        f"## Origin\n\n{d['origin']}\n\n"
        f"## Risk\n\n{d['risk']}\n\n"
        f"## Proposed remediation (not applied)\n\n{d['remediation']}\n\n"
        f"> {REVIEW_WARNING}\n\n"
        f"{fence}\n{commands}\n{fence}\n\n"
        f"## Assumptions\n\n{assumptions}\n\n"
        "_Written by landing-zone-sentinel. The agent has Reader access only and changed nothing._\n"
    )


@dataclass
class Toolbox:
    reader: AzureReader
    memory: MemoryTool
    diagnoses: BlobStore
    run_id: str
    written: list[str] = field(default_factory=list)
    diagnosed: set[tuple[str, str]] = field(default_factory=set)

    def execute(self, name: str, tool_input: dict) -> ToolOutcome:
        try:
            if name == "memory":
                return self.memory.execute(tool_input)
            if name == "get_resource":
                return self._json(self.reader.get_resource(tool_input["resource_id"]))
            if name == "get_resource_changes":
                return self._json(self.reader.get_resource_changes(tool_input["resource_id"]))
            if name == "get_policy_states":
                return self._json(self.reader.get_policy_states(tool_input["resource_id"]))
            if name == "get_policy_assignment":
                return self._json(self.reader.get_policy_assignment(tool_input["assignment_id"]))
            if name == "write_diagnosis":
                return self._write_diagnosis(tool_input)
            return ToolOutcome(f"Error: unknown tool {name}", True)
        except (ScopeError, KeyError, TypeError) as exc:
            return ToolOutcome(f"Error: {exc}", True)
        except ArmError as exc:
            log.warning("Tool %s failed: %s", name, exc)
            return ToolOutcome(f"Error: Azure returned HTTP {exc.status}. {exc}", True)

    @staticmethod
    def _json(value: dict) -> ToolOutcome:
        text = json.dumps(value, indent=1, default=str)
        if len(text) > MAX_TOOL_RESULT_CHARS:
            text = text[:MAX_TOOL_RESULT_CHARS] + "\n... (truncated)"
        return ToolOutcome(text)

    def _write_diagnosis(self, d: dict) -> ToolOutcome:
        self.reader.check_in_scope(d["resource_id"])
        now = datetime.now(timezone.utc)
        written_at = now.isoformat(timespec="seconds")
        resource_name = d["resource_id"].rstrip("/").split("/")[-1]
        base = f"{now:%Y/%m/%d}/{now:%H%M%S}-{self.run_id}-{_slug(resource_name)}"
        record = {
            **d,
            "flagged_commands": flag_commands(d["remediation_commands"]),
            "run_id": self.run_id,
            "written_at": written_at,
            "applied": False,
        }
        self.diagnoses.write(f"{base}.json", json.dumps(record, indent=2), "application/json")
        self.diagnoses.write(f"{base}.md", _to_markdown(d, self.run_id, written_at), "text/markdown; charset=utf-8")
        self.written.append(f"{base}.md")
        self.diagnosed.add(finding_key(d["resource_id"], d["policy_assignment_id"]))
        log.info("Diagnosis written: %s", base)
        return ToolOutcome(f"Diagnosis recorded at diagnoses/{base}.md")
