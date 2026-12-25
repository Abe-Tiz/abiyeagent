import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, main  # noqa: E402


class AbiyeAgentApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.tmp_dir.name) / "test_abiye_agent.db"
        db.init_db()
        self.prev_key = os.environ.pop("APP_ACCESS_KEY", None)

    def tearDown(self) -> None:
        if self.prev_key is not None:
            os.environ["APP_ACCESS_KEY"] = self.prev_key
        else:
            os.environ.pop("APP_ACCESS_KEY", None)
        self.tmp_dir.cleanup()

    def test_health_and_stats(self) -> None:
        with TestClient(main.app) as client:
            res = client.get("/api/health")
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["status"], "ok")
            self.assertIn("model", body)
            self.assertFalse(body["auth_required"])

            stats = client.get("/api/stats")
            self.assertEqual(stats.status_code, 200)
            self.assertEqual(stats.json()["total"], 0)
            self.assertGreaterEqual(stats.json()["sources_enabled"], 5)

    def test_models_registry_and_conversation_patch(self) -> None:
        with TestClient(main.app) as client:
            res = client.get("/api/models")
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertIn("default_model", data)
            model_ids = [m["id"] for m in data["items"]]
            self.assertIn("gemini-3.5-flash-lite", model_ids)
            self.assertIn("gemini-3.8-flash", model_ids)
            self.assertIn("gemini-4-helium", model_ids)
            self.assertIn("gemini-4-hydrogen", model_ids)
            self.assertIn("deepseek-chat", model_ids)
            self.assertIn("deepseek-reasoner", model_ids)
            self.assertIn("gpt-4o-mini", model_ids)
            self.assertIn("o3-mini", model_ids)
            self.assertIn("claude-sonnet-4-5", model_ids)

            # Create conversation & update title + model
            conv = db.create_conversation("Initial topic", model="gemini-3.5-flash-lite")
            patch_res = client.patch(
                f"/api/conversations/{conv['id']}",
                json={"title": "Renamed AI Thread", "model": "claude-sonnet-4-5"},
            )
            self.assertEqual(patch_res.status_code, 200)
            updated = patch_res.json()
            self.assertEqual(updated["title"], "Renamed AI Thread")
            self.assertEqual(updated["model"], "claude-sonnet-4-5")

            # Reject unsupported model IDs
            bad = client.patch(
                f"/api/conversations/{conv['id']}",
                json={"model": "unknown-model-xyz"},
            )
            self.assertEqual(bad.status_code, 400)

    def test_safe_error_handling_hides_raw_upstream_errors(self) -> None:
        with (
            patch("app.main.search_internet", return_value=[]),
            patch(
                "app.main.run_research_agent",
                side_effect=Exception("404 NOT_FOUND secret internal sdk payload details"),
            ),
            TestClient(main.app) as client,
        ):
            res = client.post(
                "/api/agent/research",
                json={"query": "test error handling", "domain_focus": "ai"},
            )
            self.assertEqual(res.status_code, 404)
            self.assertIn("X-Request-ID", res.headers)
            detail = res.json()["detail"]
            self.assertNotIn("secret internal sdk payload", detail)
            self.assertIn("unavailable", detail.lower())
            self.assertIn("Ref:", detail)

        with (
            patch("app.main.search_internet", return_value=[]),
            patch(
                "app.main.run_research_agent",
                side_effect=Exception("429 RESOURCE_EXHAUSTED quota exceeded"),
            ),
            TestClient(main.app) as client,
        ):
            res = client.post(
                "/api/agent/research",
                json={"query": "test quota error", "domain_focus": "ai"},
            )
            self.assertEqual(res.status_code, 429)
            self.assertIn("quota", res.json()["detail"].lower())

    def test_security_audit_logs_record_interactions(self) -> None:
        os.environ["APP_ACCESS_KEY"] = "my-secret-pass"
        with TestClient(main.app) as client:
            # Unauthorized attempt must be audited without leaking passphrase
            denied = client.get("/api/stats", headers={"Authorization": "Bearer wrong-pass"})
            self.assertEqual(denied.status_code, 401)

            headers = {"Authorization": "Bearer my-secret-pass"}
            created = client.post(
                "/api/sources",
                headers=headers,
                json={
                    "name": "Audit Test Feed",
                    "source_type": "search_query",
                    "value": "cybersecurity audit logging",
                    "domain": "cybersecurity",
                },
            )
            self.assertEqual(created.status_code, 200)
            src_id = created.json()["id"]
            client.delete(f"/api/sources/{src_id}", headers=headers)

            logs_res = client.get("/api/audit-logs", headers=headers)
            self.assertEqual(logs_res.status_code, 200)
            data = logs_res.json()
            self.assertGreaterEqual(data["total"], 3)
            event_types = {item["event_type"] for item in data["items"]}
            self.assertIn("auth_failed", event_types)
            self.assertIn("source_added", event_types)
            self.assertIn("source_deleted", event_types)

            serialized = str(data)
            self.assertNotIn("wrong-pass", serialized)
            self.assertNotIn("my-secret-pass", serialized)

    def test_optional_access_key_auth(self) -> None:
        os.environ["APP_ACCESS_KEY"] = "top-secret-passphrase"
        with TestClient(main.app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            self.assertTrue(health.json()["auth_required"])

            denied = client.get("/api/stats")
            self.assertEqual(denied.status_code, 401)

            allowed = client.get(
                "/api/stats",
                headers={"Authorization": "Bearer top-secret-passphrase"},
            )
            self.assertEqual(allowed.status_code, 200)

    def test_sources_crud(self) -> None:
        with TestClient(main.app) as client:
            res = client.get("/api/sources")
            self.assertEqual(res.status_code, 200)
            self.assertGreaterEqual(len(res.json()["items"]), 5)

            created = client.post(
                "/api/sources",
                json={
                    "name": "Shega Media",
                    "source_type": "search_query",
                    "value": "Shega Media Ethiopia tech",
                    "domain": "ethiopia_business",
                },
            )
            self.assertEqual(created.status_code, 200)
            src_id = created.json()["id"]

            toggled = client.patch(f"/api/sources/{src_id}/toggle")
            self.assertEqual(toggled.status_code, 200)
            self.assertEqual(toggled.json()["enabled"], 0)

            deleted = client.delete(f"/api/sources/{src_id}")
            self.assertEqual(deleted.status_code, 200)
            self.assertTrue(deleted.json()["deleted"])

    def test_briefs_sync_filter_bookmark_deep_dive_delete(self) -> None:
        sample_raw = [
            {
                "title": "New Open-Weight LLM Released",
                "url": "https://example.com/ai-model",
                "source": "AI Models",
                "domain": "ai",
                "published_at": "2026-12-24",
                "raw_text": "Benchmark improvements in reasoning.",
            },
            {
                "title": "Ethiopia Fintech Expansion",
                "url": "https://example.com/ethiopia-fintech",
                "source": "Ethiopia Tech",
                "domain": "ethiopia_business",
                "published_at": "2026-12-24",
                "raw_text": "Mobile payments grow rapidly in Addis Ababa.",
            },
        ]
        sample_analyzed = [
            {
                "title": "New Open-Weight LLM Released",
                "url": "https://example.com/ai-model",
                "source": "AI Models",
                "domain": "ai",
                "published_at": "2026-12-24",
                "summary": (
                    "A new open-weight model improves coding and reasoning benchmarks. "
                    "It runs efficiently on consumer GPUs."
                ),
                "career_takeaway": "Test quantized local inference for Ethiopian Amharic NLP workflows.",
                "relevance_score": 5,
            },
            {
                "title": "Ethiopia Fintech Expansion",
                "url": "https://example.com/ethiopia-fintech",
                "source": "Ethiopia Tech",
                "domain": "ethiopia_business",
                "published_at": "2026-12-24",
                "summary": (
                    "Digital payment adoption is accelerating across Ethiopia. "
                    "APIs and fraud detection are key growth areas."
                ),
                "career_takeaway": "Build AI-powered fraud detection and secure payment APIs.",
                "relevance_score": 4,
            },
        ]

        with (
            patch("app.main.fetch_all_sources", return_value=sample_raw),
            patch("app.main.analyze_articles", return_value=sample_analyzed),
            patch(
                "app.main.deep_dive_brief",
                return_value={
                    "technical_breakdown": "Uses MoE architecture.",
                    "security_or_ai_impact": "Low latency inference.",
                    "ethiopia_relevance": "Works well on modest hardware.",
                    "hands_on_exercise": "Run a local benchmark script.",
                },
            ),
            TestClient(main.app) as client,
        ):
            sync_res = client.post("/api/sync")
            self.assertEqual(sync_res.status_code, 200)
            self.assertEqual(sync_res.json()["new_saved"], 2)

            all_briefs = client.get("/api/briefs").json()["items"]
            self.assertEqual(len(all_briefs), 2)

            eth_briefs = client.get("/api/briefs?domain=ethiopia_business").json()["items"]
            self.assertEqual(len(eth_briefs), 1)
            self.assertEqual(eth_briefs[0]["domain"], "ethiopia_business")

            search_briefs = client.get("/api/briefs?q=fintech").json()["items"]
            self.assertEqual(len(search_briefs), 1)

            brief_id = all_briefs[0]["id"]
            bm = client.patch(f"/api/briefs/{brief_id}/bookmark")
            self.assertEqual(bm.status_code, 200)
            self.assertEqual(bm.json()["bookmarked"], 1)

            dd = client.post(f"/api/briefs/{brief_id}/deep-dive")
            self.assertEqual(dd.status_code, 200)
            self.assertEqual(dd.json()["technical_breakdown"], "Uses MoE architecture.")

            del_res = client.delete(f"/api/briefs/{brief_id}")
            self.assertEqual(del_res.status_code, 200)

    def test_research_agent_and_conversations_persistence(self) -> None:
        fake_web = [
            {
                "title": "Latest Cyber Breach Report",
                "url": "https://example.com/breach",
                "source": "Web News",
                "domain": "cybersecurity",
                "published_at": "2026-12-24",
                "raw_text": "Details on credential stuffing.",
            }
        ]
        fake_synthesis = {
            "answer": "Recent breaches highlight MFA bypass and credential stuffing.",
            "key_takeaways": ["Enforce phishing-resistant MFA."],
            "recommended_next_steps": ["Practice log analysis for auth anomalies."],
            "follow_up_questions": ["How does FIDO2 stop MFA bypass?"],
        }

        with (
            patch("app.main.search_internet", return_value=fake_web),
            patch("app.main.run_research_agent", return_value=fake_synthesis) as mock_agent,
            TestClient(main.app) as client,
        ):
            res = client.post(
                "/api/agent/research",
                json={"query": "latest cyber breaches", "domain_focus": "cybersecurity"},
            )
            self.assertEqual(res.status_code, 200)
            data = res.json()
            conv_id = data["conversation_id"]
            self.assertIn("MFA", data["answer"])
            self.assertEqual(len(data["sources"]), 1)
            self.assertEqual(len(data["follow_up_questions"]), 1)

            # Follow-up turn passes history
            res2 = client.post(
                "/api/agent/research",
                json={
                    "query": "How does FIDO2 stop MFA bypass?",
                    "domain_focus": "cybersecurity",
                    "conversation_id": conv_id,
                },
            )
            self.assertEqual(res2.status_code, 200)
            history_passed = mock_agent.call_args.kwargs.get("history")
            self.assertEqual(len(history_passed), 2)

            convs = client.get("/api/conversations").json()["items"]
            self.assertEqual(len(convs), 1)
            self.assertEqual(convs[0]["message_count"], 4)

            detail = client.get(f"/api/conversations/{conv_id}").json()
            self.assertEqual(len(detail["messages"]), 4)
            self.assertIn("research", detail["messages"][1])

            del_conv = client.delete(f"/api/conversations/{conv_id}")
            self.assertEqual(del_conv.status_code, 200)
            self.assertEqual(len(client.get("/api/conversations").json()["items"]), 0)


if __name__ == "__main__":
    unittest.main()
