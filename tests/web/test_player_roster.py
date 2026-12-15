"""Admin-only editing of the shared player roster."""
from dataclasses import replace
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from glorybond.apps.web import app as web


class PlayerAdminTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        path = root / "config.yaml"
        path.write_text("StaticVariables:\n  players: {}\nOther: unchanged\n")
        runtime = replace(web.RUNTIME, config_file=path)
        self.enterContext(patch.multiple(web, SECRET_KEY="test-admin", read_roster=partial(web.read_roster, runtime),
                                         save_roster=partial(web.save_roster, runtime=runtime)))
        self.client = TestClient(web.app)
        self.route = "/admin/funcs/user-edit"

    def test_cookie_and_cross_site_rejection(self):
        self.assertEqual(self.client.get(self.route, follow_redirects=False).status_code, 307)
        self.assertEqual(self.client.get(self.route+"/fetch-user-info").status_code, 401)
        self.assertEqual(self.client.post(self.route+"/submit-user-info", json={}).status_code, 401)
        self.client.cookies.set("AdminKey", "test-admin")
        for headers in ({}, {"Sec-Fetch-Site": "cross-site", "X-Player-Edit": "1"}):
            self.assertEqual(self.client.post(self.route+"/submit-user-info", json={}, headers=headers).status_code, 403)

    def test_save_and_reject_stale_edit(self):
        self.client.cookies.set("AdminKey", "test-admin")
        page = self.client.get(self.route)
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertNotIn("test-admin", page.text)
        self.assertIn("个人战绩", page.text)
        state = self.client.get(self.route+"/fetch-user-info").json()
        row = dict(nickname="测试", aliases=[], qq_id="", user_id="1001", role_id="12345678901234567",
                   daily_export=False, ranking=False, online=True, ai_chat=True, personal_report=False)
        body = {"revision": state["revision"], "changes": [{"op": "add", "key": "player", "data": row}]}
        headers = {"X-Player-Edit": "1"}
        result = self.client.post(self.route+"/submit-user-info", json=body, headers=headers)
        self.assertEqual(result.json()["players"]["player"], row)
        self.assertEqual(self.client.post(self.route+"/submit-user-info", json=body, headers=headers).status_code, 409)
