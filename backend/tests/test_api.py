import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import auth, db, main  # noqa: E402


class AbiyeAgentMultiUserApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.tmp_dir.name) / "test_abiye_agent.db"
        db.init_db()
        self.env_patch = patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "server-test-gemini-key",
                "ALLOW_REGISTRATION": "true",
                "DAILY_RESEARCH_QUOTA": "2",
                "DAILY_SYNC_QUOTA": "2",
                "DAILY_DEEP_DIVE_QUOTA": "2",
                "ENCRYPTION_KEY": "test-encryption-passphrase-for-unit-tests",
            },
            clear=False,
        )
        self.env_patch.start()
        # Reset cached fernet so each test uses the patched ENCRYPTION_KEY
        auth._cached_fernet = None
        auth._cached_key_source = None

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.tmp_dir.cleanup()

    def _register_user(
        self,
        client: TestClient,
        email: str,
        password: str = "StrongPass123!",
        display_name: str = "Test User",
    ) -> dict:
        res = client.post(
            "/api/auth/register",
            json={
                "email": email,
                "password": password,
                "display_name": display_name,
            },
        )
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()

    def test_health_auth_register_login_logout(self) -> None:
        with TestClient(main.app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200)
            h = health.json()
            self.assertEqual(h["status"], "ok")
            self.assertEqual(h["mode"], "multi_user")
            self.assertTrue(h["auth_required"])
            self.assertTrue(h["registration_enabled"])

            # Protected endpoint rejects unauthenticated caller
            self.assertEqual(client.get("/api/stats").status_code, 401)
            self.assertEqual(client.get("/api/models").status_code, 401)

            # First user becomes admin
            admin_data = self._register_user(client, "admin@abiye.test", display_name="Abiye Admin")
            self.assertEqual(admin_data["user"]["role"], "admin")
            self.assertEqual(admin_data["user"]["email"], "admin@abiye.test")

            me = client.get("/api/auth/me")
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.json()["user"]["email"], "admin@abiye.test")

            # Duplicate email rejected
            dup = client.post(
                "/api/auth/register",
                json={
                    "email": "admin@abiye.test",
                    "password": "AnotherPassword123!",
                    "display_name": "Dup",
                },
            )
            self.assertEqual(dup.status_code, 409)

            # Logout invalidates session
            out = client.post("/api/auth/logout")
            self.assertEqual(out.status_code, 200)
            self.assertEqual(client.get("/api/auth/me").status_code, 401)

            # Wrong password rejected
            bad = client.post(
                "/api/auth/login",
                json={"email": "admin@abiye.test", "password": "wrong-password"},
            )
            self.assertEqual(bad.status_code, 401)

            # Valid login restores session
            good = client.post(
                "/api/auth/login",
                json={"email": "admin@abiye.test", "password": "StrongPass123!"},
            )
            self.assertEqual(good.status_code, 200)
            self.assertEqual(client.get("/api/stats").status_code, 200)

            # Second user gets 'user' role
            with TestClient(main.app) as client2:
                user2 = self._register_user(client2, "guest@abiye.test", display_name="Guest")
                self.assertEqual(user2["user"]["role"], "user")

    def test_tenant_isolation_conversations_and_sources(self) -> None:
        with TestClient(main.app) as admin_client, TestClient(main.app) as user_a, TestClient(main.app) as user_b:
            self._register_user(admin_client, "admin@abiye.test", display_name="Admin")
            ua = self._register_user(user_a, "alice@abiye.test", display_name="Alice")
            self._register_user(user_b, "bob@abiye.test", display_name="Bob")

            # Alice creates a conversation and custom source
            conv = db.create_conversation(ua["user"]["id"], "Alice secret topic", model="gemini-3.5-flash-lite")
            src_res = user_a.post(
                "/api/sources",
                json={
                    "name": "Alice Feed",
                    "source_type": "search_query",
                    "value": "Ethiopia AI startups Alice",
                    "domain": "ethiopia_business",
                },
            )
            self.assertEqual(src_res.status_code, 200)
            src_id = src_res.json()["id"]

            # Bob cannot view, rename, or delete Alice's conversation
            self.assertEqual(len(user_b.get("/api/conversations").json()["items"]), 0)
            self.assertEqual(user_b.get(f"/api/conversations/{conv['id']}").status_code, 404)
            self.assertEqual(
                user_b.patch(f"/api/conversations/{conv['id']}", json={"title": "Hacked"}).status_code,
                404,
            )
            self.assertEqual(user_b.delete(f"/api/conversations/{conv['id']}").status_code, 404)

            # Bob cannot see, toggle, or delete Alice's custom source
            bob_sources = [s["name"] for s in user_b.get("/api/sources").json()["items"]]
            self.assertNotIn("Alice Feed", bob_sources)
            self.assertEqual(user_b.patch(f"/api/sources/{src_id}/toggle").status_code, 404)
            self.assertEqual(user_b.delete(f"/api/sources/{src_id}").status_code, 404)

            # Alice can rename her conversation and delete her source
            ok_patch = user_a.patch(
                f"/api/conversations/{conv['id']}",
                json={"title": "Alice Updated", "model": "claude-sonnet-4-5"},
            )
            self.assertEqual(ok_patch.status_code, 200)
            self.assertEqual(ok_patch.json()["title"], "Alice Updated")
            self.assertEqual(user_a.delete(f"/api/sources/{src_id}").status_code, 200)

    def test_shared_global_feed_with_per_user_bookmarks(self) -> None:
        sample_raw = [
            {
                "title": "New Open-Weight LLM Released",
                "url": "https://example.com/ai-model",
                "source": "AI Models",
                "domain": "ai",
                "published_at": "2026-12-24",
                "raw_text": "Benchmark improvements.",
            }
        ]
        sample_analyzed = [
            {
                "title": "New Open-Weight LLM Released",
                "url": "https://example.com/ai-model",
                "source": "AI Models",
                "domain": "ai",
                "published_at": "2026-12-24",
                "summary": "A new open-weight model improves coding and reasoning.",
                "career_takeaway": "Test quantized local inference.",
                "relevance_score": 5,
            }
        ]

        with (
            patch("app.main.fetch_all_sources", return_value=sample_raw),
            patch("app.main.analyze_articles", return_value=sample_analyzed),
            TestClient(main.app) as admin_client,
            TestClient(main.app) as user_a,
            TestClient(main.app) as user_b,
        ):
            self._register_user(admin_client, "admin@abiye.test", display_name="Admin")
            self._register_user(user_a, "alice@abiye.test", display_name="Alice")
            self._register_user(user_b, "bob@abiye.test", display_name="Bob")

            # Admin sync populates shared global feed
            sync_res = admin_client.post("/api/sync")
            self.assertEqual(sync_res.status_code, 200)
            self.assertEqual(sync_res.json()["new_saved"], 1)

            # Both Alice and Bob see the shared brief
            alice_briefs = user_a.get("/api/briefs").json()["items"]
            bob_briefs = user_b.get("/api/briefs").json()["items"]
            self.assertEqual(len(alice_briefs), 1)
            self.assertEqual(len(bob_briefs), 1)
            brief_id = alice_briefs[0]["id"]

            # Alice bookmarks it; Bob's bookmark state stays 0
            bm = user_a.patch(f"/api/briefs/{brief_id}/bookmark")
            self.assertEqual(bm.status_code, 200)
            self.assertEqual(bm.json()["bookmarked"], 1)
            self.assertEqual(user_a.get("/api/briefs?bookmarked=true").json()["items"][0]["id"], brief_id)
            self.assertEqual(len(user_b.get("/api/briefs?bookmarked=true").json()["items"]), 0)

            # Regular user cannot delete a shared global brief
            self.assertEqual(user_a.delete(f"/api/briefs/{brief_id}").status_code, 404)
            # Admin can delete a shared global brief
            self.assertEqual(admin_client.delete(f"/api/briefs/{brief_id}").status_code, 200)

    def test_quotas_and_byok_key_encryption(self) -> None:
        fake_synthesis = {
            "model_used": "gemini-3.5-flash-lite",
            "model_label": "Flash Lite",
            "answer": "Research summary.",
            "key_takeaways": ["Takeaway 1."],
            "recommended_next_steps": ["Step 1."],
            "follow_up_questions": ["Follow up?"],
        }
        with (
            patch("app.main.search_internet", return_value=[]),
            patch("app.main.run_research_agent", return_value=fake_synthesis) as mock_agent,
            TestClient(main.app) as admin_client,
            TestClient(main.app) as user_client,
        ):
            self._register_user(admin_client, "admin@abiye.test", display_name="Admin")
            self._register_user(user_client, "alice@abiye.test", display_name="Alice")

            # Quota is 2/day for non-admin using server key
            for i in range(2):
                r = user_client.post(
                    "/api/agent/research",
                    json={"query": f"query {i}", "domain_focus": "ai"},
                )
                self.assertEqual(r.status_code, 200)
                self.assertFalse(r.json()["used_byok"])

            # Third call hits HTTP 429 quota exceeded
            blocked = user_client.post(
                "/api/agent/research",
                json={"query": "query 3", "domain_focus": "ai"},
            )
            self.assertEqual(blocked.status_code, 429)

            # Save BYOK Gemini key -> stored encrypted, masked on read, bypasses quota
            raw_secret = "AIzaSy-alice-personal-key-9876"
            save_res = user_client.put(
                "/api/settings/api-keys",
                json={"provider": "gemini", "api_key": raw_secret},
            )
            self.assertEqual(save_res.status_code, 200)
            keys_res = user_client.get("/api/settings/api-keys").json()["items"]
            gemini_status = next(k for k in keys_res if k["provider"] == "gemini")
            self.assertTrue(gemini_status["configured"])
            self.assertNotIn(raw_secret, str(keys_res))

            # Models endpoint marks Gemini as key_source=byok
            models_res = user_client.get("/api/models").json()["items"]
            default_m = next(m for m in models_res if m["id"] == "gemini-3.5-flash-lite")
            self.assertEqual(default_m["key_source"], "byok")

            # Now the 3rd+ research query succeeds using BYOK override
            unblocked = user_client.post(
                "/api/agent/research",
                json={"query": "query with byok", "domain_focus": "ai"},
            )
            self.assertEqual(unblocked.status_code, 200)
            self.assertTrue(unblocked.json()["used_byok"])
            self.assertEqual(mock_agent.call_args.kwargs.get("api_key_override"), raw_secret)

            # Delete BYOK key
            del_res = user_client.delete("/api/settings/api-keys/gemini")
            self.assertEqual(del_res.status_code, 200)

    def test_safe_error_handling_and_audit_log_scoping(self) -> None:
        with (
            patch("app.main.search_internet", return_value=[]),
            patch(
                "app.main.run_research_agent",
                side_effect=Exception("404 NOT_FOUND secret internal sdk payload details"),
            ),
            TestClient(main.app) as admin_client,
            TestClient(main.app) as user_client,
        ):
            self._register_user(admin_client, "admin@abiye.test", display_name="Admin")
            self._register_user(user_client, "alice@abiye.test", display_name="Alice")

            res = user_client.post(
                "/api/agent/research",
                json={"query": "test error handling", "domain_focus": "ai"},
            )
            self.assertEqual(res.status_code, 404)
            detail = res.json()["detail"]
            self.assertNotIn("secret internal sdk payload", detail)
            self.assertIn("Ref:", detail)

            # Alice sees only her own logs; Admin sees everyone's
            alice_logs = user_client.get("/api/audit-logs").json()
            admin_logs = admin_client.get("/api/audit-logs").json()
            self.assertGreaterEqual(admin_logs["total"], alice_logs["total"])
            self.assertNotIn("admin@abiye.test", str(alice_logs))


if __name__ == "__main__":
    unittest.main()
