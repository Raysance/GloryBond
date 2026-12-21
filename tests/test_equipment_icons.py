"""QQ battle images use the equipment URLs supplied in that match, offline tests."""
from io import BytesIO
import unittest
from unittest.mock import patch

from PIL import Image

from tools.debugger import import_project_module

api = import_project_module("glorybond.integrations.api")
renderer = import_project_module("glorybond.rendering.gen_battle_res")


def icon(color):
    data = BytesIO()
    Image.new("RGB", (64, 64), color).save(data, "PNG")
    return data.getvalue()


def report(*urls):
    slots = [{"equipId": 1721, "equipIcon": url} for url in urls]
    return {"redRoles": [{"basicInfo": {"roleName": "示例"}, "battleRecords": {"finalEquips": slots}}]}


class EquipmentIconTests(unittest.TestCase):
    def test_same_url_downloaded_once_per_render_even_when_bundled_art_exists(self):
        url = "https://cdn.example.org/manage/custom_wzryequip/1721.png"
        data = report(url, url)
        generator = renderer.BattleUIGenerator()
        with (patch.object(api, "wzry_battle_image_bytes", side_effect=[icon("red"), icon("blue")]) as get,
              patch.object(renderer.zfile, "load_battle_report_image", side_effect=AssertionError("disk cache")),
              patch.object(renderer.ui.Card, "circle_image", autospec=True) as draw):
            generator.render(data)
            generator.render(data)
        self.assertEqual([call.args[0] for call in get.call_args_list], [url, url])
        colors = [call.args[1].getpixel((0, 0))[:3] for call in draw.call_args_list]
        self.assertEqual(colors, [(255, 0, 0)] * 2 + [(0, 0, 255)] * 2)

    def test_original_urls_keep_query_strings_and_failed_slots_keep_their_place(self):
        first = "https://cdn.example.org/manage/custom_wzryequip/1721.png?version=2"
        last = "https://other.example.org/renamed.jpg?size=80&v=3"
        failed = "https://cdn.example.org/manage/custom_wzryequip/1721.png?version=1"

        def download(url, *, timeout):
            if url == failed:
                raise TimeoutError()
            return icon("red" if url == first else "blue")

        data = report(first, failed, None, last, "", "/api/placeholder/40/40", "ignored")
        with (patch.object(api, "wzry_battle_image_bytes", side_effect=download) as get,
              patch.object(renderer.ui.Card, "circle_image", autospec=True) as draw):
            renderer.BattleUIGenerator().render(data)
        self.assertCountEqual([call.args[0] for call in get.call_args_list], [first, failed, last])
        self.assertEqual([call.args[2] for call in draw.call_args_list], [182, 182 + 3 * 43])
        self.assertEqual([call.args[1].getpixel((0, 0))[:3] for call in draw.call_args_list],
                         [(255, 0, 0), (0, 0, 255)])
