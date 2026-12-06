"""Read-only access to the watched landing zone through Azure Resource Manager.

Every call is a read, made with the sentinel's managed identity, which holds
only the Reader role on the landing zone. The scope checks below are a second
fence: the agent cannot even ask about resources outside the landing zone."""

from __future__ import annotations

import logging
import re
import time

import httpx

ARM = "https://management.azure.com"
ARM_SCOPE = "https://management.azure.com/.default"

POLICY_INSIGHTS_API = "2019-10-01"
POLICY_AUTHORIZATION_API = "2023-04-01"
RESOURCE_GRAPH_API = "2022-10-01"

_SAFE_ID = re.compile(r"^/[A-Za-z0-9/_.()\-]+$")
_ASSIGNMENT = re.compile(r"/providers/microsoft\.authorization/policyassignments/[^/]+$", re.IGNORECASE)
_DEFINITION = re.compile(r"/providers/microsoft\.authorization/policy(set)?definitions/[^/]+$", re.IGNORECASE)

log = logging.getLogger(__name__)


class ScopeError(ValueError):
    pass


def _is_safe_id(value: object) -> bool:
    """A resource ID made of safe characters, without "." or ".." segments
    (an HTTP client may resolve them and leave the watched scope)."""
    return (
        isinstance(value, str)
        and bool(_SAFE_ID.match(value))
        and not any(part in (".", "..") for part in value.split("/"))
    )


class ArmError(RuntimeError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"ARM returned {status}: {body[:500]}")
        self.status = status


class AzureReader:
    def __init__(
        self,
        credential,
        landing_zone_scope: str,
        subscription_id: str,
        http: httpx.Client | None = None,
    ) -> None:
        self._credential = credential
        self._scope = landing_zone_scope.rstrip("/").lower()
        self._subscription = subscription_id
        self._http = http or httpx.Client(timeout=30.0)
        self._token: str | None = None
        self._token_expires = 0.0
        # Which API answered get_policy_states last: this is the runtime
        # answer to "does Reader allow policyStates/queryResults?".
        self.policy_states_source: str | None = None

    # -- plumbing ------------------------------------------------------------

    def _bearer(self) -> str:
        if self._token is None or time.time() > self._token_expires - 300:
            token = self._credential.get_token(ARM_SCOPE)
            self._token, self._token_expires = token.token, float(token.expires_on)
        return self._token

    def _call(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        response = self._http.request(
            method,
            ARM + path,
            params=params,
            json=body,
            headers={"Authorization": f"Bearer {self._bearer()}"},
        )
        if response.status_code >= 400:
            raise ArmError(response.status_code, response.text)
        return response.json() if response.content else {}

    def _resource_graph(self, query: str) -> list[dict]:
        result = self._call(
            "POST",
            "/providers/Microsoft.ResourceGraph/resources",
            params={"api-version": RESOURCE_GRAPH_API},
            body={"subscriptions": [self._subscription], "query": query},
        )
        return result.get("data", [])

    # -- scope checks --------------------------------------------------------

    def check_in_scope(self, resource_id: str) -> str:
        if not _is_safe_id(resource_id):
            raise ScopeError(f"Not a valid Azure resource ID: {resource_id!r}")
        lowered = resource_id.rstrip("/").lower()
        if lowered != self._scope and not lowered.startswith(self._scope + "/"):
            raise ScopeError(f"{resource_id} is outside the watched landing zone ({self._scope}).")
        return resource_id.rstrip("/")

    # -- tools ---------------------------------------------------------------

    def get_resource(self, resource_id: str) -> dict:
        resource_id = self.check_in_scope(resource_id)
        rows = self._resource_graph(
            "resources"
            f" | where id =~ '{resource_id}'"
            " | project id, name, type, location, kind, sku, tags, properties"
        )
        if not rows:
            return {"found": False, "resource_id": resource_id}
        return {"found": True, "resource": rows[0]}

    def get_resource_changes(self, resource_id: str) -> dict:
        """Who created or changed the resource, when and through which client,
        from the resourcechanges table of Azure Resource Graph."""
        resource_id = self.check_in_scope(resource_id)
        rows = self._resource_graph(
            "resourcechanges"
            " | extend changeTime = todatetime(properties.changeAttributes.timestamp),"
            " targetResourceId = tostring(properties.targetResourceId)"
            f" | where targetResourceId =~ '{resource_id}'"
            " | top 20 by changeTime desc"
            " | project changeTime, changeType = tostring(properties.changeType),"
            " changedBy = tostring(properties.changeAttributes.changedBy),"
            " changedByType = tostring(properties.changeAttributes.changedByType),"
            " clientType = tostring(properties.changeAttributes.clientType),"
            " operation = tostring(properties.changeAttributes.operation),"
            " correlationId = tostring(properties.changeAttributes.correlationId),"
            " changes = properties.changes"
        )
        return {"resource_id": resource_id, "changes": rows}

    def get_policy_states(self, resource_id: str) -> dict:
        resource_id = self.check_in_scope(resource_id)
        try:
            result = self._call(
                "POST",
                f"{resource_id}/providers/Microsoft.PolicyInsights/policyStates/latest/queryResults",
                params={"api-version": POLICY_INSIGHTS_API, "$top": "50"},
            )
            self.policy_states_source = "policy_insights"
            states = [
                {
                    key: row.get(key)
                    for key in (
                        "timestamp",
                        "complianceState",
                        "policyAssignmentId",
                        "policyAssignmentName",
                        "policyDefinitionId",
                        "policyDefinitionName",
                        "policyDefinitionAction",
                        "policyDefinitionReferenceId",
                    )
                }
                for row in result.get("value", [])
            ]
            return {"source": self.policy_states_source, "states": states}
        except ArmError as exc:
            if exc.status != 403:
                raise
            # Reader may not cover policyStates/queryResults/action: fall back
            # to the policyresources table of Azure Resource Graph.
            log.warning("policyStates/queryResults denied (403); falling back to Resource Graph")

        rows = self._resource_graph(
            "policyresources"
            " | where type =~ 'microsoft.policyinsights/policystates'"
            f" | where tolower(tostring(properties.resourceId)) == tolower('{resource_id}')"
            " | project timestamp = properties.timestamp,"
            " complianceState = properties.complianceState,"
            " policyAssignmentId = properties.policyAssignmentId,"
            " policyDefinitionId = properties.policyDefinitionId,"
            " policyDefinitionAction = properties.policyDefinitionAction,"
            " policyDefinitionReferenceId = properties.policyDefinitionReferenceId"
        )
        self.policy_states_source = "resource_graph"
        return {"source": self.policy_states_source, "states": rows}

    def get_policy_assignment(self, assignment_id: str) -> dict:
        if not _is_safe_id(assignment_id) or not _ASSIGNMENT.search(assignment_id):
            raise ScopeError(f"Not a policy assignment ID: {assignment_id!r}")
        if not assignment_id.lower().startswith(f"/subscriptions/{self._subscription.lower()}"):
            raise ScopeError("Only assignments in the watched subscription can be read.")
        assignment = self._call("GET", assignment_id, params={"api-version": POLICY_AUTHORIZATION_API})
        properties = assignment.get("properties", {})
        result = {
            "id": assignment.get("id"),
            "displayName": properties.get("displayName"),
            "description": properties.get("description"),
            "enforcementMode": properties.get("enforcementMode"),
            "parameters": properties.get("parameters"),
            "nonComplianceMessages": properties.get("nonComplianceMessages"),
            "policyDefinitionId": properties.get("policyDefinitionId"),
        }
        definition_id = properties.get("policyDefinitionId") or ""
        if _DEFINITION.search(definition_id):
            try:
                definition = self._call("GET", definition_id, params={"api-version": POLICY_AUTHORIZATION_API})
                dprops = definition.get("properties", {})
                result["definition"] = {
                    "displayName": dprops.get("displayName"),
                    "description": dprops.get("description"),
                    "policyRule": dprops.get("policyRule"),
                }
            except ArmError as exc:
                # A subscription-level custom definition is not readable with
                # Reader on a resource group only.
                result["definition"] = f"unavailable (HTTP {exc.status})"
        return result
