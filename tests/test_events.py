import json
import unittest

from sentinel.events import latest_per_finding, parse_message

RESOURCE = "/subscriptions/sub/resourceGroups/rg-lzs-landingzone/providers/Microsoft.Storage/storageAccounts/stdemo"
ASSIGNMENT = "/subscriptions/sub/resourceGroups/rg-lzs-landingzone/providers/Microsoft.Authorization/policyAssignments/lzs-no-public-blob"


def event(event_type="Microsoft.PolicyInsights.PolicyStateCreated", state="NonCompliant", ts="2026-12-06T10:00:00Z", subject=RESOURCE):
    return {
        "id": "evt-1",
        "topic": "/subscriptions/sub",
        "subject": subject,
        "eventType": event_type,
        "eventTime": ts,
        "dataVersion": "1",
        "metadataVersion": "1",
        "data": {
            "timestamp": ts,
            "policyAssignmentId": ASSIGNMENT,
            "policyDefinitionId": "/subscriptions/sub/providers/Microsoft.Authorization/policyDefinitions/lzs-storage-no-public-blob-access",
            "policyDefinitionReferenceId": "",
            "complianceState": state,
            "subscriptionId": "sub",
            "complianceReasonCode": "",
        },
    }


class ParseTests(unittest.TestCase):
    def test_single_event_object(self):
        events = parse_message(json.dumps(event()).encode())
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].resource_id, RESOURCE)
        self.assertEqual(events[0].compliance_state, "NonCompliant")
        self.assertEqual(events[0].policy_assignment_id, ASSIGNMENT)

    def test_array_and_unknown_types(self):
        body = json.dumps([event(), event(event_type="Microsoft.Storage.BlobCreated")])
        self.assertEqual(len(parse_message(body)), 1)

    def test_latest_per_finding(self):
        older = parse_message(json.dumps(event(ts="2026-12-06T10:00:00Z")))[0]
        newer = parse_message(json.dumps(event(event_type="Microsoft.PolicyInsights.PolicyStateChanged", ts="2026-12-06T11:00:00Z")))[0]
        other = parse_message(json.dumps(event(subject=RESOURCE + "2")))[0]
        result = latest_per_finding([newer, older, other])
        self.assertEqual(len(result), 2)
        self.assertIn(newer, result)
        self.assertNotIn(older, result)


if __name__ == "__main__":
    unittest.main()
