from unittest.mock import patch

from django.test import SimpleTestCase


class HealthProbeTests(SimpleTestCase):
    @patch("apps.common.views.connection")
    @patch("apps.common.views.cache")
    def test_redis_outage(self, cache, connection):
        cache.set.side_effect = ConnectionError("private details")
        with self.assertLogs("pumzika.health", level="WARNING") as logs:
            response = self.client.get("/health/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"ready": False, "database": "ok", "redis": "error"})
        self.assertNotIn("private details", str(logs.output))
        self.assertEqual(self.client.get("/health/live/").status_code, 200)

    @patch("apps.common.views.connection")
    @patch("apps.common.views.cache")
    def test_database_outage_and_recovery(self, cache, connection):
        cache.get.return_value = "ok"
        connection.cursor.side_effect = ConnectionError()
        with self.assertLogs("pumzika.health", level="WARNING"):
            response = self.client.get("/health/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"ready": False, "database": "error", "redis": "ok"})
        connection.cursor.side_effect = None
        self.assertEqual(self.client.get("/health/ready/").status_code, 200)
