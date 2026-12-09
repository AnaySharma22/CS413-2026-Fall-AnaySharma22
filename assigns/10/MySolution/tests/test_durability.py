"""Item 10: restart survival, interrupted transactions, backup/restore."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import ApiClient, build_app
from studio_db.db import Database, restore_from

PASSWORD = "correct horse battery"


class DurabilityTests(unittest.TestCase):
    def test_data_and_accounts_survive_reopen(self):
        tmp = tempfile.TemporaryDirectory(prefix="a10-dur-")
        root = Path(tmp.name)
        try:
            app, config, db = build_app(root)
            client = ApiClient(app)
            client.register("zoe", PASSWORD)
            client.login("zoe", PASSWORD)
            response, body = client.json(
                "POST", "/api/v1/programs", {"name": "keep", "source": "7"}
            )
            self.assertEqual(response.status_code, 201)
            program_id = body["program"]["id"]
            db.close()

            app2, config2, db2 = build_app(root)
            client2 = ApiClient(app2)
            client2.login("zoe", PASSWORD)
            response, body = client2.json(
                "GET", f"/api/v1/programs/{program_id}", csrf=False, origin=False
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(body["program"]["source"], "7")
        finally:
            for handle in (locals().get("db"), locals().get("db2")):
                if handle is not None:
                    try:
                        handle.close()
                    except Exception:
                        pass
            tmp.cleanup()

    def test_interrupted_transaction_leaves_consistent_state(self):
        tmp = tempfile.TemporaryDirectory(prefix="a10-tx-")
        root = Path(tmp.name)
        try:
            app, config, db = build_app(root)
            client = ApiClient(app)
            client.register("txuser", PASSWORD)
            client.login("txuser", PASSWORD)
            response, body = client.json("POST", "/api/v1/collections", {"name": "c"})
            self.assertEqual(response.status_code, 201)
            cid = body["collection"]["id"]
            before_rev = body["collection"]["revision"]
            _, me = client.json("GET", "/api/v1/auth/me", csrf=False, origin=False)
            owner_id = me["user"]["id"]

            # Simulate a crash mid-mutation: begin, write a case, do not commit.
            with db.lock():
                db.begin()
                db.execute(
                    "INSERT INTO cases(id, collection_id, owner_id, position, name, source, "
                    "expected_json, description) VALUES (?, ?, ?, 0, 'ghost', '1', ?, '')",
                    ("ghostcase", cid, owner_id, '{"kind":"value","value":"1"}'),
                )
                # Intentionally roll back instead of commit (process kill analogue).
                db.rollback()

            response, body = client.json(
                "GET", f"/api/v1/collections/{cid}", csrf=False, origin=False
            )
            self.assertEqual(body["collection"]["revision"], before_rev)
            self.assertEqual(body["collection"]["cases"], [])
            self.assertEqual(db.integrity_check(), "ok")
        finally:
            try:
                db.close()
            except Exception:
                pass
            tmp.cleanup()

    def test_backup_restore_and_integrity(self):
        tmp = tempfile.TemporaryDirectory(prefix="a10-bak-")
        root = Path(tmp.name)
        try:
            app, config, db = build_app(root)
            client = ApiClient(app)
            client.register("bak", PASSWORD)
            client.login("bak", PASSWORD)
            client.json("POST", "/api/v1/programs", {"name": "p", "source": "1"})
            backup = root / "backups" / "manual.db"
            db.backup_to(backup)
            probe = Database(backup)
            self.assertEqual(probe.integrity_check(), "ok")
            probe.close()
            client.json("POST", "/api/v1/programs", {"name": "later", "source": "2"})
            db.close()
            restore_from(backup, config.database_path)
            app2, _, db2 = build_app(root)
            client2 = ApiClient(app2)
            client2.login("bak", PASSWORD)
            response, body = client2.json("GET", "/api/v1/programs", csrf=False, origin=False)
            names = {item["name"] for item in body["items"]}
            self.assertEqual(names, {"p"})
            self.assertEqual(db2.integrity_check(), "ok")
        finally:
            for handle in (locals().get("db"), locals().get("db2"), locals().get("probe")):
                if handle is not None:
                    try:
                        handle.close()
                    except Exception:
                        pass
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
