import os
import tempfile
import unittest
from pathlib import Path

_TEST_DB = tempfile.NamedTemporaryFile(prefix="dcn_test_", suffix=".db", delete=False)
_TEST_DB.close()
os.environ["DCN_DATABASE_PATH"] = _TEST_DB.name

from fastapi.testclient import TestClient  # noqa: E402

from app.db import clear_messages, init_db  # noqa: E402
from app.main import app, dedup_engine  # noqa: E402
from app.processing.priority_classifier import analyze_urgency  # noqa: E402


class DcnApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)

    def setUp(self):
        dedup_engine.reset()
        clear_messages()

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        db_path = Path(_TEST_DB.name)
        if db_path.exists():
            try:
                db_path.unlink()
            except OSError:
                pass

    def test_health_check(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ONLINE")

    def test_priority_classifier_critical_bleeding(self):
        result = analyze_urgency("Emergency assistance needed, severe bleeding")
        self.assertEqual(result["priority_label"], "CRITICAL")
        self.assertTrue(result["requires_immediate_dispatch"])

    def test_process_and_list_saved_message(self):
        payload = {
            "sender_id": "NODE_A8F4",
            "timestamp": 1710000000.0,
            "message": "Emergency assistance needed, severe bleeding",
            "latitude": 21.1901,
            "longitude": 81.2862,
            "is_sos_button": False,
        }
        created = self.client.post("/api/v1/ingress/packet", json=payload)
        self.assertEqual(created.status_code, 201)
        body = created.json()
        self.assertEqual(body["status"], "PROCESSED")
        self.assertEqual(body["packet_id"], "PKT_1710000000_A8F4")
        self.assertEqual(body["triage_info"]["priority_label"], "CRITICAL")

        listed = self.client.get("/api/v1/messages")
        self.assertEqual(listed.status_code, 200)
        listing = listed.json()
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["messages"][0]["sender_id"], "NODE_A8F4")
        self.assertEqual(listing["messages"][0]["message"], payload["message"])
        self.assertEqual(listing["messages"][0]["priority_label"], "CRITICAL")
        self.assertEqual(listing["messages"][0]["processing_status"], "PROCESSED")
        self.assertFalse(listing["messages"][0]["is_sos_button"])

    def test_duplicate_packet_is_not_stored_twice(self):
        payload = {
            "sender_id": "NODE_A8F4",
            "timestamp": 1710000001.0,
            "message": "Need shelter after flood",
            "latitude": 21.1901,
            "longitude": 81.2862,
            "is_sos_button": False,
        }
        first = self.client.post("/api/v1/ingress/packet", json=payload)
        second = self.client.post("/api/v1/ingress/packet", json=payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json()["status"], "PROCESSED")
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.json()["status"], "DISCARDED")
        self.assertIn("Duplicate packet suppressed", second.json()["reason"])

        listed = self.client.get("/api/v1/messages")
        self.assertEqual(listed.json()["count"], 1)

    def test_get_message_by_id_and_missing(self):
        payload = {
            "sender_id": "NODE_B12C",
            "timestamp": 1710000002.0,
            "message": "Need food and water",
            "is_sos_button": True,
        }
        created = self.client.post("/api/v1/ingress/packet", json=payload)
        self.assertEqual(created.status_code, 201)

        listed = self.client.get("/api/v1/messages")
        message_id = listed.json()["messages"][0]["id"]

        found = self.client.get(f"/api/v1/messages/{message_id}")
        self.assertEqual(found.status_code, 200)
        record = found.json()
        self.assertEqual(record["sender_id"], "NODE_B12C")
        self.assertTrue(record["is_sos_button"])
        self.assertEqual(record["priority_label"], "CRITICAL")

        missing = self.client.get("/api/v1/messages/999999")
        self.assertEqual(missing.status_code, 404)

        invalid = self.client.get("/api/v1/messages/0")
        self.assertEqual(invalid.status_code, 400)

    def test_invalid_packet_returns_422(self):
        response = self.client.post("/api/v1/ingress/packet", json={"message": "missing sender"})
        self.assertEqual(response.status_code, 422)

    def test_cors_allows_local_dashboard_origin(self):
        response = self.client.get(
            "/api/v1/messages",
            headers={"Origin": "http://127.0.0.1:5500"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("access-control-allow-origin"), "http://127.0.0.1:5500")


if __name__ == "__main__":
    unittest.main()
