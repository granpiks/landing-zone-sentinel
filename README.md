# landing-zone-sentinel

An always-on, read-only Claude agent that watches an Azure landing zone. When Azure Policy flags a resource as non-compliant, the agent wakes up, investigates with Reader permissions only, and writes a diagnosis: the problem, the risk, and a proposed remediation for a human to apply. It never changes anything.

It applies the pattern from Anthropic's article [Building always-on agents](https://claude.com/resources/articles/building-always-on-agents) to Azure-native building blocks: an event inbox, one worker per conversation, file-based memory, and permissions held by managed identities instead of secrets.

> Status: MVP, not deployed yet. The Terraform plan is validated (28 resources); deployment waits for Claude quota on Foundry. One event source, one guardrail, one model. See [Verified and open points](#verified-and-open-points) and [Roadmap](#roadmap).

## Why not just Azure Policy or Defender for Cloud?

They detect, and for this demo's rule they are enough: built-in policies already block anonymous blob access (`Deny`) or correct it (`Modify`) without any agent. The sentinel is not meant to replace them. It shows a pattern for what comes after detection:

- **Investigate, not only detect.** Policy says a resource is non-compliant. An agent can look at the context a person would check: the resource, its tags, the assignment's intent, and (roadmap) who created it and through which deployment.
- **Remember.** File-based memory lets it notice that a finding is recurring, or already reported.
- **Custom rules.** Defender for Cloud can show an organization's own policies as recommendations, but their remediation text is whatever the policy author wrote. The agent reads the assignment's intent and the resource, and proposes a concrete fix.
- **Push, not pull.** The diagnosis is written when the event arrives, without anyone opening the portal or asking a chat assistant.
- **Read-only by construction.** Proposals for a human, which security teams accept more easily than automatic remediation in production.

The storage account scenario is deliberately simple and reproducible: the point is the architecture, not this rule.

## Scenario

1. Someone creates a storage account that allows anonymous blob access in the landing zone.
2. Azure Policy evaluates it (about 15 minutes after creation) and marks it `NonCompliant` against the assignment *Landing zone: no anonymous blob access* (effect `Audit`).
3. Azure Policy emits `Microsoft.PolicyInsights.PolicyStateCreated`. An Event Grid system topic delivers it to a Service Bus queue, with the landing zone's subscription ID as the session ID.
4. A Function picks up the session, so only one agent run per landing zone happens at a time, and hands the pending events to Claude.
5. Claude reads its memory, inspects the resource, its policy states and the assignment, writes a diagnosis to Blob Storage, and updates its memory.

No step needs a person. The diagnosis lands in the `diagnoses` container as Markdown and JSON:

```text
diagnoses/2026/12/06/143012-3f9c2a1b-stpublic04211.md
diagnoses/2026/12/06/143012-3f9c2a1b-stpublic04211.json
runs/2026/12/06/3f9c2a1b.json          <- run record: events, turns, tokens, outcome
```

## Architecture

```mermaid
flowchart LR
  subgraph LZ["Landing zone (rg-lzs-landingzone)"]
    R["Storage account<br/>allowBlobPublicAccess = true"]
    P["Policy assignment<br/>effect: Audit"]
  end

  subgraph PLAT["Sentinel platform (rg-lzs-platform)"]
    EG["Event Grid system topic<br/>Microsoft.PolicyInsights.PolicyStates"]
    SB[("Service Bus queue 'inbox'<br/>sessions = one per landing zone")]
    FN["Function (Flex Consumption)<br/>agent loop"]
    ST[("Blob Storage<br/>agent-memory / diagnoses")]
    AI["Microsoft Foundry<br/>Claude Sonnet 5.5"]
    MI(["User-assigned managed identity"])
  end

  P -- evaluates --> R
  P -- "PolicyStateCreated / Changed" --> EG
  EG -- "managed identity, SessionId = data.subscriptionId" --> SB
  SB -- "session lock" --> FN
  FN -- "Messages API, Entra ID token" --> AI
  FN -- "Reader only" --> LZ
  FN -- "memory tool, diagnoses" --> ST
  MI -. "used by" .- FN
```

| Article building block | Here |
| --- | --- |
| Inbox, one worker per conversation | Service Bus Standard queue with sessions: exclusive lock per session, ordered delivery |
| Memory | Claude's [memory tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool) (`memory_20250818`), executed by the Function against a blob container |
| Permissions | One user-assigned managed identity, `Reader` on the landing zone; no API key, SAS key or connection string anywhere |
| Wake-up on events | Event Grid system topic for Azure Policy state changes |
| Re-checks, daily digest, outbox, approvals | Not in the MVP ([Roadmap](#roadmap)) |

### Design choices

- **Plain Messages API loop, no Agent SDK.** The Function calls Claude with the `AnthropicFoundry` client from the `anthropic` Python package and runs its own tool loop ([`src/sentinel/agent.py`](src/sentinel/agent.py)). The Claude Agent SDK embeds the Claude Code CLI, which is heavy for a Function and gives the agent capabilities (shell, file editing) it must not have here.
- **Explicit building blocks rather than Durable Functions.** Each piece of the pattern is an Azure resource you can point at. Microsoft Agent Framework's durable extension is a valid alternative.
- **Claude on Foundry, Hosted on Azure** (model version `2`), so inference runs on Azure infrastructure and is billed through the Azure Marketplace.
- **Read-only by construction.** The agent's tools are three reads (`get_resource`, `get_policy_states`, `get_policy_assignment`) plus `write_diagnosis` and `memory`, which write only to the sentinel's own storage. The managed identity holds `Reader` on the landing zone, and the tools also refuse any resource ID outside it.
- **Untrusted input.** Resource names, tags and properties are attacker-controllable in a real tenant. The system prompt tells the model to treat them as data, and the tool fence above limits what a manipulated agent could read.

## Security model

Every permission is in [`infra/rbac.tf`](infra/rbac.tf):

| Identity | Role | Scope | Why |
| --- | --- | --- | --- |
| Sentinel (user-assigned) | Reader | Landing zone resource group | Investigate resources and policy |
| Sentinel | Cognitive Services User | Foundry account | Call Claude with an Entra ID token |
| Sentinel | Azure Service Bus Data Receiver | `inbox` queue | Receive events |
| Sentinel | Storage Blob Data Owner | Sentinel storage account | Functions runtime, package, memory, diagnoses |
| Sentinel | Monitoring Metrics Publisher | Application Insights | Telemetry with Entra ID auth |
| Event Grid topic (system-assigned) | Azure Service Bus Data Sender | `inbox` queue | Deliver events |

Local authentication is disabled on Foundry (`disableLocalAuth`), Service Bus (`local_auth_enabled = false`), Storage (`shared_access_key_enabled = false`) and Application Insights.

## Deploy

### Prerequisites

- An Azure subscription with a pay-as-you-go billing method. Claude on Foundry excludes free trial, student, startup-credit, CSP and credit-only sponsored subscriptions ([Microsoft Learn](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-claude)).
- Owner on the subscription, or Contributor plus a role that can create role assignments, policy definitions and policy assignments.
- Terraform 1.9 or later, Azure CLI signed in (`az login`). The CLI also deploys the Function code.

### Steps

```powershell
./scripts/bootstrap-state.ps1                         # once: state storage, writes infra/backend.hcl
cd infra
Copy-Item terraform.tfvars.example terraform.tfvars   # then edit it
terraform init -backend-config=backend.hcl
terraform plan -out tfplan
terraform apply tfplan
```

`terraform apply` creates everything, including the Claude deployment, the Event Grid subscription and the Function code (remote build).

The Terraform state lives in a dedicated storage account with shared keys disabled. Terraform reads it with your Entra ID token (`use_azuread_auth = true` in [`infra/backend.tf`](infra/backend.tf)) and locks it during each run (native Blob Storage locking), so no state file sits in a shell session or on a laptop. That account is in its own resource group and survives `terraform destroy`. To check the code without Azure, run `terraform init -backend=false` then `terraform validate`.

> **Azure Marketplace.** Deploying a Claude model on Foundry subscribes to Anthropic's offer on Azure Marketplace and accepts its terms (the `modelProviderData` block, as in [Azure-Samples/claude](https://github.com/Azure-Samples/claude)). The variable `accept_anthropic_marketplace_terms` defaults to `false` and the plan fails until you set it to `true`.

### Run the scenario

```powershell
./scripts/demo.ps1        # creates a non-compliant storage account and waits for the diagnosis
./scripts/cleanup.ps1     # removes the demo storage accounts
terraform -chdir=infra destroy
```

Expect 15 to 35 minutes between creating the resource and reading the diagnosis: Azure Policy reports a new resource's compliance about 15 minutes after the deployment, and Event Grid can take up to 20 minutes to deliver policy state events ([Microsoft Learn](https://learn.microsoft.com/azure/governance/policy/concepts/event-overview)). The agent run itself should take a minute or two (not measured yet).

## Cost

Prices for Sweden Central from the Azure retail prices API (2026-12-05) and Anthropic's published Claude prices. Estimates, not measurements.

| Item | Cost |
| --- | --- |
| Service Bus Standard (the only fixed cost) | 0.0123 € per hour, so about 8.98 € per month |
| Claude Sonnet 5.5 on Foundry | $2 per million input tokens, $10 per million output tokens |
| One diagnosis (estimate: about 50k input and 5k output tokens over 5 to 6 turns) | about $0.15 |
| Event Grid, Functions Flex Consumption, Storage, Log Analytics | expected within free grants or a few cents at demo volume |

Total: about 10 € per month left running, plus about $0.15 per finding. Run `terraform destroy` between demos to bring the fixed cost to zero.

## Verified and open points

| Point | Status |
| --- | --- |
| Policy state events: types, schema, `NonCompliant` filter, subject = resource ID | Verified in Microsoft Learn |
| Event Grid to Service Bus: `SessionId` as a dynamic delivery property, managed identity delivery | Verified in Microsoft Learn; set through `azapi` because the `azurerm` event subscription does not apply delivery properties to queue endpoints |
| Claude Sonnet 5.5 on Foundry: Hosted on Azure, Global Standard, memory tool supported | Verified in Microsoft Learn |
| Does `Reader` allow `policyStates/queryResults`? | **Tested at runtime.** Reader includes `policyStates/queryResults/read`, but the API is a POST and may require `.../action`. The tool tries Policy Insights first and falls back to Azure Resource Graph on HTTP 403. Each run record says which one answered (`policy_states_source`). |
| Can Reader on the resource group read a subscription-level custom policy definition? | Assumed not. The assignment carries a description and a non-compliance message, so the agent has the rule's intent either way. |
| Flex Consumption with a session-enabled Service Bus trigger and `cardinality = many` (Python v2 model) | Assumed, to confirm at first deployment |
| `terraform init`, `validate`, `plan` | Verified on 2026-12-06 in Azure Cloud Shell (Terraform 1.17.0): 28 resources to add, no warnings |
| Claude quota (`claude-sonnet-5-5`, Global Standard, Sweden Central) | **Blocking.** Microsoft Learn documents a pay-as-you-go default of 40 RPM; a new pay-as-you-go subscription showed 0. Increase requested on 2026-12-06; `terraform apply` waits for it. |

## Repository layout

```text
infra/        Terraform: Foundry and Claude, Service Bus, Event Grid, Function, Storage, identity, RBAC, policy
  backend.tf             remote state (azurerm backend, Entra ID auth)
src/          Function app (Python 3.11)
  function_app.py        Service Bus trigger, sessions enabled
  sentinel/agent.py      the agent loop
  sentinel/tools.py      tool definitions and dispatch
  sentinel/azure_read.py read-only ARM, Resource Graph and Policy Insights calls
  sentinel/memory.py     memory tool handler on Blob Storage
scripts/      Terraform state bootstrap, demo and cleanup
tests/        unit tests with fakes (python -m unittest discover -s tests -t .)
.github/      CI: terraform fmt and validate, unit tests
```

## Roadmap

1. Ownership and origin: query Azure Resource Graph resource changes (`changedBy`, `clientType`, `operation`; last 14 days) to find who created or changed the resource and how, and point the remediation at the source, for example the Terraform module, rather than the portal. Reader on the landing zone is enough for Resource Graph; reading the Activity Log through its subscription-level API may need a subscription-scope role.
2. Re-checks: the agent schedules a Service Bus message to itself ("check again in 2 hours") and closes the finding when the resource is compliant.
3. Daily digest through a timer-triggered Function that drops an event in the inbox.
4. Outbox: a `send` tool backed by a second queue.
5. Human approval before any remediation, through API Management.
6. More event sources: budget alerts, RBAC changes.
7. Evals on recorded events, and measured costs.

## Credits

- Foundry and Claude deployment resource shapes adapted from [Azure-Samples/claude](https://github.com/Azure-Samples/claude) (MIT).
- Pattern from Anthropic, [Building always-on agents](https://claude.com/resources/articles/building-always-on-agents).
