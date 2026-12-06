# Inbox: Service Bus queue with sessions. One session per landing zone means
# one worker at a time per landing zone, in order.

resource "azurerm_servicebus_namespace" "this" {
  #checkov:skip=CKV_AZURE_204:Public network access kept for the MVP: no VNet yet (README, Known limitations). SAS keys are disabled, Entra ID only.
  #checkov:skip=CKV_AZURE_199:Double encryption needs Premium; Standard is the cheapest tier with sessions.
  #checkov:skip=CKV_AZURE_201:Microsoft-managed keys; customer-managed keys need Premium and are out of scope for a demo.
  #checkov:skip=CKV_AZURE_202:A namespace identity is only used for customer-managed keys, which are not used here.
  name                = local.names.servicebus
  resource_group_name = azurerm_resource_group.platform.name
  location            = var.location
  sku                 = "Standard" # Basic has no sessions
  local_auth_enabled  = false      # Entra ID only, no SAS keys
  minimum_tls_version = "1.2"
  tags                = var.tags
}

resource "azurerm_servicebus_queue" "inbox" {
  name         = local.queue_name
  namespace_id = azurerm_servicebus_namespace.this.id

  requires_session                     = true
  lock_duration                        = "PT5M"
  max_delivery_count                   = 5
  default_message_ttl                  = "P1D"
  dead_lettering_on_message_expiration = true
}

# Event Grid system topic for Azure Policy state changes, scoped to the
# subscription (the narrowest scope the topic type accepts).
resource "azurerm_eventgrid_system_topic" "policy_states" {
  name                = local.names.system_topic
  resource_group_name = azurerm_resource_group.platform.name
  location            = "global"
  source_resource_id  = "/subscriptions/${var.subscription_id}"
  topic_type          = "Microsoft.PolicyInsights.PolicyStates"
  tags                = var.tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_role_assignment" "topic_sends_to_inbox" {
  scope                = azurerm_servicebus_queue.inbox.id
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_eventgrid_system_topic.policy_states.identity[0].principal_id
}

# Role assignments take time to propagate; Event Grid checks delivery access.
resource "time_sleep" "rbac_propagation" {
  depends_on      = [azurerm_role_assignment.topic_sends_to_inbox]
  create_duration = "90s"
}

# The event subscription is written with azapi: the azurerm resource does not
# apply delivery properties (SessionId) to Service Bus queue endpoints.
resource "azapi_resource" "policy_to_inbox" {
  type      = "Microsoft.EventGrid/systemTopics/eventSubscriptions@2022-06-15"
  name      = "policy-noncompliant-to-inbox"
  parent_id = azurerm_eventgrid_system_topic.policy_states.id

  body = {
    properties = {
      eventDeliverySchema = "EventGridSchema"

      deliveryWithResourceIdentity = {
        identity = {
          type = "SystemAssigned"
        }
        destination = {
          endpointType = "ServiceBusQueue"
          properties = {
            resourceId = azurerm_servicebus_queue.inbox.id
            deliveryAttributeMappings = [
              {
                # One session per subscription. This demo watches one resource
                # group of it; several watched groups in one subscription would
                # share a session and be handled one batch at a time.
                name = "SessionId"
                type = "Dynamic"
                properties = {
                  sourceField = "data.subscriptionId"
                }
              }
            ]
          }
        }
      }

      filter = {
        # A new non-compliant resource raises PolicyStateCreated; a resource
        # that drifts raises PolicyStateChanged.
        includedEventTypes = [
          "Microsoft.PolicyInsights.PolicyStateCreated",
          "Microsoft.PolicyInsights.PolicyStateChanged",
        ]
        subjectBeginsWith = azurerm_resource_group.landing_zone.id
        advancedFilters = [
          {
            operatorType = "StringIn"
            key          = "data.complianceState"
            values       = ["NonCompliant"]
          }
        ]
      }

      retryPolicy = {
        maxDeliveryAttempts      = 30
        eventTimeToLiveInMinutes = 1440
      }
    }
  }

  depends_on = [time_sleep.rbac_propagation]
}
