"""Exercise the real Web share queue consumer without connecting to QQ or Redis."""

import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from nonebot.adapters.onebot.v11 import MessageSegment
from PIL import Image

from glorybond.apps.web.battle_actions import BATTLE_SHARE_QUEUE_KEY
from glorybond.rendering import annual_share
from glorybond.storage import annual_reports as reports
from tests.web.test_annual_reports import Example

try:
    import fakeredis
except ImportError:
    fakeredis = None


class FrameTests(unittest.TestCase):
    def test_no_blank_frame_and_remove_readiness_strip(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "frame.png"
            im = Image.new("RGB", (1000, 2105), "white")
            im.save(path)
            with self.assertRaises(RuntimeError):
                annual_share._jpeg(path)
            im.paste(annual_share._MARKER, (0, 0, 1000, 5))
            im.save(path)
            with Image.open(io.BytesIO(annual_share._jpeg(path))) as result:
                self.assertEqual(result.format, "JPEG")
                self.assertEqual(result.size, (1000, 2100))
                self.assertEqual(result.getpixel((2, 2)), (255, 255, 255))

    def test_reject_changed_page_or_asset_and_block_external_requests(self):
        state = annual_share.PageSelection(
            edition="a" * 24,
            page=3,
            pick=1,
            mode="direct",
            answers=[],
            feedback="",
            emphasis=False,
            sound=False,
            uncovered=False,
            detail=False,
        )
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            assets = folder / "source"
            assets.mkdir()
            webp = reports.digest(b"image") + ".webp"
            (assets / webp).write_bytes(b"image")
            html = (
                '<head></head><body>const shareEdition="'
                + state.edition
                + '";assets/'
                + webp
                + "</body>"
            ).encode()
            with self.assertRaises(ValueError):
                annual_share._document(
                    html.replace(b"a" * 24, b"b" * 24), assets, state, folder
                )
            page = annual_share._document(html, assets, state, folder)
            self.assertIn(b"default-src 'none'", page)
            self.assertIn(b'id="captureState"', page)
            self.assertNotIn(b"connect-src 'self'", page)
            (assets / webp).write_bytes(b"corrupt")
            with tempfile.TemporaryDirectory() as second, self.assertRaises(ValueError):
                annual_share._document(html, assets, state, Path(second))


@unittest.skipUnless(fakeredis, "Install fakeredis to test the one-time queue")
class ShareQueueTests(Example, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.setup_example()
        self.manifest["profiles"][reports.role_id(self.players["2"])]["gameName"] = (
            "峡谷旅人"
        )
        self.role = self.share_example()
        self.db = fakeredis.FakeRedis()
        (self.directory / "qq-ready").write_text(self.bundle.version)

    async def test_queued_image_uses_only_the_configured_group_and_never_calls_battle(
        self,
    ):
        from glorybond.config import settings
        from glorybond.features import facade
        from tests.test_daily_report_delivery import handler

        send = Mock()
        error = Mock()
        runner = handler(
            "src/glorybond/apps/qq/scheduler.py",
            "run_web_shared_btls_processor",
            {
                "dmc": SimpleNamespace(redis_deamon_share_btl=self.db),
                "json": json,
                "asyncio": asyncio,
                "MessageSegment": MessageSegment,
                "REDIS_KEY_BATTLE_SHARE_QUEUE": BATTLE_SHARE_QUEUE_KEY,
                "add_msg": send,
                "report_exception": error,
                "confs": {"QQBot": {"group_qid": 123}},
            },
        )
        image = b"test frame"
        reports.enqueue_frame(self.db, BATTLE_SHARE_QUEUE_KEY, self.role, image)
        raw = self.db.lindex(BATTLE_SHARE_QUEUE_KEY, 0)
        key = reports.PREFIX + "frame:" + json.loads(raw)["annual_frame"]
        self.assertGreater(self.db.ttl(key), 0)
        self.assertNotIn(image, raw)
        self.db.lpush(BATTLE_SHARE_QUEUE_KEY, raw)
        with (
            patch.multiple(
                settings,
                data_root=str(self.root),
                players=self.players,
                reload_players=Mock(),
            ),
            patch.object(facade, "btldetail_process") as battle,
        ):
            await runner()
            await runner()
            error.assert_not_called()
            send.assert_called_once_with(
                MessageSegment.text("来自 峡谷旅人 的年度报告的分享：\n")
                + MessageSegment.image(image),
                msg_type="group",
                to_id=123,
            )
            self.assertEqual(
                [seg.type for seg in send.call_args.args[0]], ["text", "image"]
            )
            self.assertFalse(self.db.exists(key))
            battle.assert_not_called()

    async def test_pause_version_change_and_expiry_drop_pending_frames(self):
        for case in ("pause", "change", "expired"):
            reports.enqueue_frame(self.db, BATTLE_SHARE_QUEUE_KEY, self.role, b"x")
            job = json.loads(self.db.rpop(BATTLE_SHARE_QUEUE_KEY))
            if case == "pause":
                (self.directory / "qq-paused").touch()
            elif case == "change":
                job["binding"] = "b" * 64
            else:
                self.db.delete(reports.PREFIX + "frame:" + job["annual_frame"])
            self.assertIsNone(reports.take_frame(self.db, job, self.root, self.players))
            (self.directory / "qq-paused").unlink(missing_ok=True)
            self.assertIsNone(reports.take_frame(self.db, job, self.root, self.players))
