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


    def test_deep_dive_sqlite_cache_and_refresh(self) -> None:
        sample_brief = {
            "title": "Critical CVE Advisory",
            "url": "https://example.com/cve-test",
            "source": "CISA KEV",
            "domain": "cybersecurity",
            "published_at": "2026-12-26",
            "summary": "A critical vulnerability is actively exploited.",
            "career_takeaway": "Patch immediately and review logs.",
            "relevance_score": 5,
        }
        fake_dive = {
            "model_used": "gemini-3.5-flash-lite",
            "model_label": "Flash Lite",
            "technical_breakdown": "Heap overflow in parser.",
            "security_or_ai_impact": "Remote code execution.",
            "ethiopia_relevance": "Check banking/telecom gateways.",
            "hands_on_exercise": "Write a detection rule.",
        }
        db.save_briefs([sample_brief], user_id=None)

        with (
            patch("app.main.deep_dive_brief", return_value=fake_dive) as mock_dd,
            TestClient(main.app) as admin_client,
            TestClient(main.app) as user_client,
        ):
            self._register_user(admin_client, "admin@abiye.test", display_name="Admin")
            self._register_user(user_client, "alice@abiye.test", display_name="Alice")
            brief_id = user_client.get("/api/briefs").json()["items"][0]["id"]

            # 1st call generates and caches (counts 1 against quota)
            r1 = user_client.post(f"/api/briefs/{brief_id}/deep-dive", json={})
            self.assertEqual(r1.status_code, 200)
            self.assertFalse(r1.json()["cached"])
            self.assertEqual(mock_dd.call_count, 1)

            # 2nd call hits cache (zero LLM calls, zero quota increment)
            r2 = user_client.post(f"/api/briefs/{brief_id}/deep-dive", json={})
            self.assertEqual(r2.status_code, 200)
            self.assertTrue(r2.json()["cached"])
            self.assertEqual(mock_dd.call_count, 1)

            # Feed list exposes has_deep_dive=1
            listed = user_client.get("/api/briefs").json()["items"][0]
            self.assertEqual(listed["has_deep_dive"], 1)

            # Force refresh bypasses cache and regenerates
            r3 = user_client.post(f"/api/briefs/{brief_id}/deep-dive", json={"refresh": True})
            self.assertEqual(r3.status_code, 200)
            self.assertFalse(r3.json()["cached"])
            self.assertEqual(mock_dd.call_count, 2)

    def test_research_stream_sse_events(self) -> None:
        fake_web = [
            {
                "title": "SSE Streaming News",
                "url": "https://example.com/sse",
                "source": "Tech News",
                "domain": "ai",
                "published_at": "2026-12-26",
                "raw_text": "Streaming improves UX.",
            }
        ]
        fake_synthesis = {
            "model_used": "gemini-3.5-flash-lite",
            "model_label": "Flash Lite",
            "answer": "Server-Sent Events stream responses smoothly to the browser.",
            "key_takeaways": ["Use X-Accel-Buffering: no behind proxies."],
            "recommended_next_steps": ["Test with curl -N."],
            "follow_up_questions": ["How does SSE compare to WebSockets?"],
        }
        with (
            patch("app.main.search_internet", return_value=fake_web),
            patch("app.main.run_research_agent", return_value=fake_synthesis),
            TestClient(main.app) as client,
        ):
            self._register_user(client, "admin@abiye.test", display_name="Admin")
            res = client.post(
                "/api/agent/research/stream",
                json={"query": "how does SSE work", "domain_focus": "ai"},
            )
            self.assertEqual(res.status_code, 200)
            self.assertIn("text/event-stream", res.headers.get("content-type", ""))
            body = res.text
            self.assertIn("event: status", body)
            self.assertIn("event: sources", body)
            self.assertIn("event: token", body)
            self.assertIn("event: done", body)
            self.assertIn("Server-Sent Events", body)


    def test_admin_dashboard_user_management_and_rbac(self) -> None:
        with (
            TestClient(main.app) as admin_client,
            TestClient(main.app) as user_client,
        ):
            admin_data = self._register_user(admin_client, "admin@abiye.test", display_name="Admin")
            admin_id = admin_data["user"]["id"]
            user_data = self._register_user(user_client, "alice@abiye.test", display_name="Alice")
            alice_id = user_data["user"]["id"]

            # Non-admin receives 403 on all admin routes
            self.assertEqual(user_client.get("/api/admin/overview").status_code, 403)
            self.assertEqual(user_client.get("/api/admin/users").status_code, 403)
            self.assertEqual(user_client.get("/api/admin/settings").status_code, 403)

            # Admin receives overview KPIs, 7-day activity, and top models
            ov = admin_client.get("/api/admin/overview")
            self.assertEqual(ov.status_code, 200)
            ov_json = ov.json()
            self.assertEqual(ov_json["users"]["total"], 2)
            self.assertEqual(ov_json["users"]["admins"], 1)
            self.assertEqual(len(ov_json["daily_activity"]), 7)
            self.assertIn("top_models", ov_json)

            # Admin cannot suspend, demote, or delete self
            self.assertEqual(
                admin_client.patch(f"/api/admin/users/{admin_id}", json={"is_active": False}).status_code,
                400,
            )
            self.assertEqual(
                admin_client.patch(f"/api/admin/users/{admin_id}", json={"role": "user"}).status_code,
                400,
            )
            self.assertEqual(admin_client.delete(f"/api/admin/users/{admin_id}").status_code, 400)

            # Suspending Alice invalidates her active session and blocks login
            susp = admin_client.patch(f"/api/admin/users/{alice_id}", json={"is_active": False})
            self.assertEqual(susp.status_code, 200)
            self.assertEqual(susp.json()["is_active"], 0)
            self.assertEqual(user_client.get("/api/auth/me").status_code, 401)
            blocked_login = user_client.post(
                "/api/auth/login",
                json={"email": "alice@abiye.test", "password": "StrongPass123!"},
            )
            self.assertEqual(blocked_login.status_code, 403)

            # Reactivating Alice restores login
            react = admin_client.patch(f"/api/admin/users/{alice_id}", json={"is_active": True})
            self.assertEqual(react.status_code, 200)
            self.assertEqual(react.json()["is_active"], 1)
            ok_login = user_client.post(
                "/api/auth/login",
                json={"email": "alice@abiye.test", "password": "StrongPass123!"},
            )
            self.assertEqual(ok_login.status_code, 200)

            # Revoke sessions clears active session
            rev = admin_client.post(f"/api/admin/users/{alice_id}/revoke-sessions")
            self.assertEqual(rev.status_code, 200)
            self.assertGreaterEqual(rev.json()["revoked"], 1)
            self.assertEqual(user_client.get("/api/auth/me").status_code, 401)

            # Live settings override disables registration & updates quotas
            s_patch = admin_client.patch(
                "/api/admin/settings",
                json={
                    "allow_registration": False,
                    "daily_research_quota": 5,
                    "daily_sync_quota": 3,
                    "daily_deep_dive_quota": 4,
                },
            )
            self.assertEqual(s_patch.status_code, 200)
            self.assertFalse(s_patch.json()["allow_registration"])
            self.assertEqual(s_patch.json()["daily_research_quota"], 5)
            self.assertFalse(admin_client.get("/api/health").json()["registration_enabled"])
            closed = user_client.post(
                "/api/auth/register",
                json={"email": "new@abiye.test", "password": "StrongPass123!", "display_name": "New"},
            )
            self.assertEqual(closed.status_code, 403)

            # Admin can delete user
            del_res = admin_client.delete(f"/api/admin/users/{alice_id}")
            self.assertEqual(del_res.status_code, 200)
            self.assertEqual(admin_client.get("/api/admin/overview").json()["users"]["total"], 1)

    def test_bootstrap_admin_seed_is_idempotent(self) -> None:
        pw_hash = auth.hash_password("SeededAdminPass123!")
        first = db.ensure_admin_seed("seeded@abiye.test", pw_hash, "Seeded Admin")
        self.assertIsNotNone(first)
        self.assertEqual(first["role"], "admin")
        second = db.ensure_admin_seed("seeded@abiye.test", pw_hash, "Seeded Admin")
        self.assertIsNone(second)
        users = db.admin_list_users()
        self.assertEqual(len(users), 1)
        self.assertEqual(users[0]["email"], "seeded@abiye.test")


if __name__ == "__main__":
    unittest.main()
