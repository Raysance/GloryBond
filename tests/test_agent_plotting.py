import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from fontTools.ttLib import TTFont
from matplotlib.image import BboxImage
from matplotlib.offsetbox import AnnotationBbox
from matplotlib.patches import Patch
from PIL import Image

from glorybond.agent import remote_worker, sandbox_worker
from glorybond.agent.plot_renderer import _frost, render_chart
from glorybond.agent.tools.plotting import PlotArgs, build_plot_code, hero_columns

CATALOG = json.loads((Path(__file__).parents[1] / "resources/agent/plots/catalog.json").read_text())


class PlotTests(unittest.TestCase):
    def tearDown(self):
        plt.close("all")

    def test_parameters_are_data_and_theme_default_is_declarative(self):
        args = PlotArgs(
            dataset_id="d",
            x="name",
            y="count",
            title="'; __import__('os').system('false'); '",
        )
        dataset = {
            "rows": [{"name": "A", "count": 3}],
            "columns": ["name", "count"],
            "truncated": True,
        }
        catalog = copy.deepcopy(CATALOG)
        catalog["default_theme"] = "midnight"
        captured = []
        namespace = {
            "df": dataset["rows"],
            "plot_themes": catalog["themes"],
            "render_chart": lambda *values: captured.append(values),
        }
        exec(build_plot_code(args, dataset, catalog), namespace)
        self.assertEqual(captured[0][1]["title"], args.title)
        self.assertEqual(captured[0][2]["name"], "月白")
        self.assertTrue(captured[0][1]["caption"].startswith("查询结果已截断"))

    def test_unknown_fields_and_themes_fail_before_execution(self):
        dataset = {"rows": [{"x": 1, "y": 2}], "columns": ["x", "y"]}
        for args in [
            PlotArgs(dataset_id="d", x="x", y="y", value="missing"),
            PlotArgs(dataset_id="d", x="x", y="y", theme="missing"),
        ]:
            with self.assertRaises(ValueError):
                build_plot_code(args, dataset, CATALOG)

    def test_font_subset_has_two_weights_and_both_chinese_and_numbers(self):
        path = Path(__file__).parents[1] / "resources/fonts/noto-sans-sc/NotoSansSC-VF.ttf"
        with TemporaryDirectory() as tmp:
            paths = sandbox_worker.card_fonts(path, "胜率", Path(tmp))
            for weight, path in zip([400, 700], paths, strict=True):
                with TTFont(path) as font:
                    self.assertNotIn("fvar", font)
                    self.assertEqual(font["OS/2"].usWeightClass, weight)
                    self.assertTrue(set(map(ord, "胜率75%")) <= font.getBestCmap().keys())

    def test_frost_varies_without_changing_analysis_rng(self):
        theme = CATALOG["themes"]["aurora"]
        before = np.random.get_state()
        # Compare large regions so changing only the grain won't pass.
        generators = [np.random.default_rng(seed) for seed in range(6)]
        with patch.object(np.random, "default_rng", side_effect=generators):
            samples = [_frost(theme["wash"], theme["background"], 160, 120) for _ in generators]
        corners = np.array([sample[:20, :30].mean(axis=(0, 1)) for sample in samples])
        self.assertGreater(np.ptp(corners, axis=0).max(), 10)
        np.testing.assert_equal(before, np.random.get_state())

    def test_every_theme_fades_to_a_light_canvas(self):
        for name, theme in CATALOG["themes"].items():
            with self.subTest(theme=name):
                background = np.array(matplotlib.colors.to_rgb(theme["background"])) * 255
                self.assertGreaterEqual(background.min(), 245)
                self.assertGreater(len(set(theme["wash"])), 2)
                for tint in theme["wash"]:
                    self.assertGreater(min(matplotlib.colors.to_rgb(tint)), 0.70)
                header = _frost(theme["wash"], theme["background"], 160, 120)
                np.testing.assert_allclose(
                    header[-1], np.broadcast_to(background, header[-1].shape), atol=1
                )

    def test_chart_has_one_header_texture_without_a_panel(self):
        for name, theme in CATALOG["themes"].items():
            with self.subTest(theme=name):
                render_chart({"x": [1, 2], "y": [3, 4]}, {"kind": "line", "x": "x", "y": "y"}, theme)
                fig = plt.gcf()
                self.assertEqual(fig.axes[0].get_facecolor()[-1], 0)
                (header,) = [a for a in fig.artists if isinstance(a, BboxImage)]
                self.assertGreater(header.bbox.y0, fig.bbox.y0)
                self.assertGreaterEqual(header.bbox.y1, fig.bbox.y1)
                for artist in fig.artists:
                    if isinstance(artist, Patch):
                        self.assertEqual(artist.get_facecolor()[-1], 0)
                        self.assertEqual(artist.get_edgecolor()[-1], 0)
                plt.close(fig)

    def test_bar_chart_uses_thin_tracks_and_highlights_the_maximum_in_place(self):
        theme = CATALOG["themes"]["aurora"]
        params = {
            "kind": "bar",
            "x": "name",
            "y": "rate",
            "unit": "%",
            "title": "Rate",
            "subtitle": "March",
        }
        render_chart({"name": ["A", "B", "C"], "rate": [55, 70, 45]}, params, theme)
        fig = plt.gcf()
        ax = fig.axes[0]
        tracks, bars = ax.patches[::2], ax.patches[1::2]
        self.assertEqual([bar.get_width() for bar in bars], [55, 70, 45])
        self.assertEqual([bar.get_width() for bar in tracks], [100] * 3)
        self.assertAlmostEqual(bars[0].get_window_extent().height * 72 / fig.dpi, 6)
        self.assertEqual(
            matplotlib.colors.to_hex(bars[1].get_facecolor()), theme["bar_highlight"].lower()
        )
        self.assertEqual(bars[0].get_facecolor(), bars[2].get_facecolor())
        self.assertEqual(
            [t.get_text() for t in fig.texts], ["Rate", "March", "A", "55%", "B", "70%", "C", "45%"]
        )
        self.assertEqual(fig.texts[1].get_ha(), "right")

    def test_long_heading_stacks_above_explicit_bar_labels_and_preserves_caption(self):
        params = {
            "kind": "bar",
            "x": "name",
            "y": "score",
            "title": "Average score by player",
            "subtitle": "Ranked games from the past three months with at least ten appearances",
            "x_label": "Player",
            "y_label": "Average",
            "caption": "Only the first three results are shown.",
        }
        render_chart({"name": ["A", "B", "C"], "score": [9, 7, 3]}, params, CATALOG["themes"]["aurora"])
        fig = plt.gcf()
        boxes = {t.get_text(): t.get_window_extent() for t in fig.texts}
        self.assertGreater(boxes[params["title"]].y0, boxes[params["subtitle"]].y1)
        self.assertGreater(boxes[params["subtitle"]].y0, boxes["Player"].y1)
        self.assertGreater(boxes["Average"].y0, boxes["9"].y1)
        self.assertGreater(boxes["C"].y0, boxes[params["caption"]].y1)

    def test_only_displayed_hero_fields_select_portraits(self):
        args = PlotArgs(dataset_id="d", x="nickname", y="score", group="hero_name")
        self.assertEqual(hero_columns(args), [])
        self.assertEqual(hero_columns(args.model_copy(update={"kind": "line"})), ["hero_name"])
        self.assertEqual(hero_columns(args.model_copy(update={"x_label": "英雄"})), ["nickname"])
        with self.assertRaises(ValueError):
            hero_columns(args.model_copy(update={"hero_field": "score"}))

    def test_portraits_are_unique_official_names_and_fixed_size_with_text_fallback(self):
        refs = SimpleNamespace(
            catalogs={
                "heroes": {
                    "records": [
                        {"name": "A", "id": "12"},
                        {"name": "B", "id": "13"},
                        {"name": "B", "id": "14"},
                        {"name": "C", "id": "-1"},
                        {"name": "D", "id": "123"},
                    ]
                }
            }
        )
        rows = [{"hero": name, "score": i} for i, name in enumerate(["A", "B", "C", "D", "https://bad"])]
        cfg = {"PlayerClient": {"hero_avatar_url_template": "https://example.test/{hero_id}"}}

        def load(urls):
            self.assertEqual(list(urls), ["https://example.test/12", "https://example.test/123"])
            return {"https://example.test/12": Image.new("RGB", (120, 80), "red")}

        with (
            patch.dict(remote_worker.CONTEXT, cfg=cfg),
            patch.object(remote_worker, "reference_data", return_value=refs),
        ):
            raw = remote_worker.plot_portraits(rows, ["hero"], load)
        icons = sandbox_worker.decode_portraits(raw)
        self.assertEqual(list(icons), ["A"])
        self.assertEqual(icons["A"].shape, (96, 96, 4))
        self.assertEqual(icons["A"][0, 0, 3], 0)
        self.assertEqual(icons["A"][48, 48, 3], 255)
        params = {"kind": "bar", "x": "hero", "y": "score", "unit": "%"}
        render_chart(rows, params, CATALOG["themes"]["aurora"], portraits={"hero": icons})
        fig = plt.gcf()
        texts = [text.get_text() for text in fig.texts]
        self.assertNotIn("A", texts)
        self.assertTrue({"B", "C", "D", "https://bad", "0%", "4%"} <= set(texts))
        self.assertEqual(sum(isinstance(a, AnnotationBbox) for a in fig.axes[0].artists), 1)
        self.assertEqual(fig.axes[0].get_xlim(), (0, 100))

    def test_long_hero_ranking_keeps_order_portraits_and_one_scale(self):
        records = [{"id": str(i + 1), "name": f"H{i}"} for i in range(61)]
        rows = [{"hero_name": r["name"], "games": 61 - i} for i, r in enumerate(records)]
        refs = SimpleNamespace(catalogs={"heroes": {"records": records}})
        cfg = {"PlayerClient": {"hero_avatar_url_template": "https://example.test/{hero_id}"}}
        batches = []

        def load(urls):
            batches.append(len(urls))
            return {url: Image.new("RGB", (96, 96), (int(url.rsplit("/", 1)[1]), 0, 0)) for url in urls}

        args = PlotArgs(
            dataset_id="d",
            x="hero_name",
            y="games",
            x_label="Hero",
            y_label="Games",
            title="Games by hero this season",
            subtitle="All recorded matches in the current season",
        )
        with (
            patch.dict(remote_worker.CONTEXT, cfg=cfg),
            patch.object(remote_worker, "reference_data", return_value=refs),
        ):
            raw = remote_worker.plot_portraits(rows, hero_columns(args), load)
        self.assertEqual(batches, [40, 21])
        icons = sandbox_worker.decode_portraits(raw)
        result = render_chart(
            rows, args.model_dump(), CATALOG["themes"]["aurora"], portraits={"hero_name": icons}
        )
        self.assertEqual(result["rows"], 61)
        fig = plt.gcf()
        left, right = fig.axes
        self.assertEqual([len(ax.artists) for ax in fig.axes], [31, 30])
        self.assertEqual(
            [int(a.offsetbox.get_data()[48, 48, 0]) for ax in fig.axes for a in ax.artists],
            list(range(1, 62)),
        )
        self.assertEqual(
            [p.get_width() for ax in fig.axes for p in ax.patches[1::2]], list(range(61, 0, -1))
        )
        self.assertEqual(left.get_xlim(), (0, 61))
        self.assertEqual(right.get_xlim(), left.get_xlim())
        self.assertAlmostEqual(left.bbox.width, right.bbox.width)
        self.assertLess(left.bbox.x1, right.bbox.x0)
        self.assertGreater(fig.texts[0].get_window_extent().y0, fig.texts[1].get_window_extent().y1)
        self.assertNotEqual(left.patches[1].get_facecolor(), right.patches[1].get_facecolor())

    def test_split_bar_limits_and_shared_zero_axis(self):
        for count in (30, 31, 200):
            with self.subTest(count=count):
                result = render_chart(
                    {"x": list(range(count)), "y": list(range(-1, count - 1))},
                    {"kind": "bar", "x": "x", "y": "y", "annotate": False},
                    CATALOG["themes"]["aurora"],
                )
                fig = plt.gcf()
                self.assertEqual(result["rows"], count)
                self.assertEqual(len(fig.axes), 1 if count == 30 else 2)
                self.assertEqual(sum(len(ax.get_yticks()) for ax in fig.axes), count)
                self.assertLess(fig.bbox.width * fig.bbox.height, 16_000_000)
                for ax in fig.axes:
                    self.assertEqual(ax.get_xlim(), fig.axes[0].get_xlim())
                    self.assertLess(ax.get_xlim()[0], 0)
                plt.close(fig)
        with self.assertRaisesRegex(ValueError, "200"):
            render_chart(
                {"x": range(201), "y": range(201)},
                {"kind": "bar", "x": "x", "y": "y"},
                CATALOG["themes"]["aurora"],
            )

    def test_donut_lists_small_slices_and_zero_without_changing_total(self):
        render_chart(
            {"type": ["a", "b", "c"], "n": [99, 1, 0]},
            {"kind": "donut", "x": "type", "y": "n"},
            CATALOG["themes"]["sunset"],
        )
        chart, table = plt.gcf().axes
        self.assertIn("100", [t.get_text() for t in chart.texts])
        self.assertTrue({"99.0%", "1.0%", "0.0%"} <= {t.get_text() for t in table.texts})

    def test_coincident_endpoints_have_separate_labels_and_legend_outside_plot(self):
        rows = [{"day": x, "n": x, "team": name} for name in "ABC" for x in (1, 2)]
        render_chart(
            rows, {"kind": "line", "x": "day", "y": "n", "group": "team"}, CATALOG["themes"]["midnight"]
        )
        ax = plt.gcf().axes[0]
        self.assertGreaterEqual(ax.legend_.get_window_extent().y0, ax.bbox.y1)
        boxes = [t.get_window_extent(ax.figure.canvas.get_renderer()) for t in ax.texts]
        self.assertEqual(len(boxes), 3)
        self.assertEqual(len({t.get_position()[1] for t in ax.texts}), 3)
        self.assertTrue(all(line.get_ydata().tolist() == [1, 2] for line in ax.lines))

    def test_heatmap_preserves_query_order_for_text_categories(self):
        rows = [{"day": name, "h": 0, "n": i} for i, name in enumerate(["Wed", "Thu", "Fri"])]
        render_chart(
            rows, {"kind": "heatmap", "x": "h", "y": "day", "value": "n"}, CATALOG["themes"]["aurora"]
        )
        ax = plt.gcf().axes[0]
        self.assertEqual([t.get_text() for t in ax.get_yticklabels()], ["Wed", "Thu", "Fri"])
        self.assertEqual(ax.images[0].get_array().tolist(), [[0], [1], [2]])

    def test_heatmap_missing_values_stay_missing_and_duplicate_cells_reject(self):
        data = pd.DataFrame(
            [
                {"day": "Mon", "hour": 0, "count": 4},
                {"day": "Tue", "hour": 1, "count": 2},
            ]
        )
        p = {"kind": "heatmap", "x": "hour", "y": "day", "value": "count"}
        result = render_chart(data, p, CATALOG["themes"]["aurora"])
        self.assertEqual(result["missing_cells"], 2)
        shown = plt.gcf().axes[0].images[0].get_array()
        self.assertEqual(int(np.ma.getmaskarray(shown).sum()), 2)
        with self.assertRaisesRegex(ValueError, "重复"):
            render_chart(pd.concat([data, data]), p, CATALOG["themes"]["aurora"])

    def test_heatmap_fills_and_aggregates_only_when_explicit(self):
        data = pd.DataFrame(
            [
                {"day": "Mon", "hour": 0, "count": 4},
                {"day": "Mon", "hour": 0, "count": 3},
                {"day": "Tue", "hour": 1, "count": 2},
            ]
        )
        result = render_chart(
            data,
            {
                "kind": "heatmap",
                "x": "hour",
                "y": "day",
                "value": "count",
                "aggregation": "sum",
                "fill_value": 0,
            },
            CATALOG["themes"]["midnight"],
        )
        self.assertEqual(result["missing_cells"], 0)
        self.assertEqual(float(plt.gcf().axes[0].images[0].get_array()[0, 0]), 7.0)

    def test_line_sorts_dates_and_preserves_actual_values_without_smoothing(self):
        data = pd.DataFrame(
            [
                {"date": "2026-10-03", "score": 4},
                {"date": "2026-10-01", "score": 2},
                {"date": "2026-10-02", "score": 8},
            ]
        )
        original = data.copy(deep=True)
        render_chart(
            data,
            {"kind": "line", "x": "date", "y": "score"},
            CATALOG["themes"]["sunset"],
        )
        self.assertEqual(plt.gcf().axes[0].lines[0].get_ydata().tolist(), [2.0, 8.0, 4.0])
        pd.testing.assert_frame_equal(data, original)

    def test_non_finite_metrics_and_invalid_donut_are_rejected(self):
        for kind, value in [
            ("bar", float("nan")),
            ("line", float("inf")),
            ("donut", -1),
        ]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                render_chart(
                    pd.DataFrame([{"name": "A", "value": value}]),
                    {"kind": kind, "x": "name", "y": "value"},
                    CATALOG["themes"]["aurora"],
                )


class PlotToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_authorized_chart_templates_request_portraits(self):
        from agent_runtime import Principal, ToolRegistry
        from glorybond.agent.capabilities import Capabilities
        from glorybond.agent.tools.application import register_application_tools

        rows = [{"hero_name": "A", "wins": 1}]
        dataset = {"columns": list(rows[0]), "rows": rows}
        registry = ToolRegistry()
        bridge = SimpleNamespace(call=AsyncMock(return_value={"artifacts": []}))
        register_application_tools(registry, service=Capabilities(bridge), catalogs={"plots": CATALOG})
        for allowed in (True, False):
            scopes = {"python.execute", "reference.read"} if allowed else {"python.execute"}
            ctx = SimpleNamespace(
                resource=lambda key: dataset, principal=Principal("user", frozenset(scopes))
            )
            args = PlotArgs(dataset_id="d", x="hero_name", y="wins")
            await registry.tools["render_plot"].handler(args, ctx)
            rpc = bridge.call.await_args.kwargs
            self.assertEqual(rpc.get("hero_columns", []), ["hero_name"] if allowed else [])
            self.assertEqual(rpc["data"], {"d": rows})
            await registry.tools["execute_python"].handler(
                SimpleNamespace(code="result = len(df)", dataset_ids=["d"]), ctx
            )
            self.assertNotIn("hero_columns", bridge.call.await_args.kwargs)


if __name__ == "__main__":
    unittest.main()
