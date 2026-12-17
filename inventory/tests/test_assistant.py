from unittest.mock import Mock, patch

from django.test import TestCase, override_settings
from django.urls import reverse

from .base import Fixtures


class AssistantTests(Fixtures, TestCase):
    def setUp(self):
        self.make_fixtures()
        self.receive(3)
        self.client.force_login(self.user)

    @override_settings(OPENAI_API_KEY="")
    def test_low_stock_answer_uses_live_inventory(self):
        response = self.client.post(reverse("assistant_chat"), {"message": "Which products are low on stock?"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("Widget (P1) has 3", response.json()["answer"])

    def test_question_is_required_and_limited(self):
        empty = self.client.post(reverse("assistant_chat"), {"message": " "})
        long = self.client.post(reverse("assistant_chat"), {"message": "x" * 1201})
        self.assertEqual(empty.status_code, 400)
        self.assertEqual(long.status_code, 400)

    def test_health_check_is_public_and_checks_database(self):
        self.client.logout()
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    @override_settings(OPENAI_API_KEY="test-secret", OPENAI_MODEL="test-model")
    @patch("inventory.assistant.requests.post")
    def test_ai_answer_uses_server_key_and_live_snapshot(self, post):
        response = Mock()
        response.json.return_value = {"output": [{"type": "message", "content": [
            {"type": "output_text", "text": "Widget stock is 3."}
        ]}]}
        post.return_value = response

        result = self.client.post(reverse("assistant_chat"), {"message": "How much Widget is left?"})

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["answer"], "Widget stock is 3.")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-secret")
        sent = post.call_args.kwargs["json"]
        self.assertEqual(sent["model"], "test-model")
        self.assertFalse(sent["store"])
        self.assertIn('"sku": "P1"', sent["input"][0]["content"])

