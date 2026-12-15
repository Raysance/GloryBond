"""Reference relationships are data, not heuristics attached to SQL answers."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_runtime import Principal, RunRequest, ToolRegistry
from agent_runtime.models import ToolContext
from glorybond.agent.tools.application import register_application_tools
from agent_runtime.tools.executor import execute
from glorybond.agent.tools.reference_data import ReferenceData, account_id_binding


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "resources/agent/reference_data/manifest.json").read_text())


def values():
    return {
        "players": {
            "p1": dict(nickname="示例玩家74", aliases=["甲", "Dog"], qq_id=10001, user_id=20001, role_id=30001, ai_chat=True),
            "p2": dict(nickname="KK", aliases=["乙"], qq_id=10002, ai_chat=True),
            "p3": dict(nickname="KK", qq_id=10002, ai_chat=True),
            "extra": dict(nickname="KK", user_id=20002, ai_chat=True),
        },
        "steam_userlist": {"p1": 2000000128},
        "idname": {"游戏名": "p1"},
        "sameuser": {"p2": ["p2", "p3"]},
        "HeroList": {"112": "鲁班七号"},
        "HeroName_replacements": {"112": "卤蛋"},
        "ranklist": {"最强王者": 50, "荣耀王者": 50},
        "common_expr": {"tsg": "图书馆", "library": "图书馆"},
        "api_key": "must-never-be-included",
    }


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.references = ReferenceData(MANIFEST, values(), source="fixture")

    def test_names_aliases_reverse_aliases_and_ids_share_one_record(self):
        for term in ["甲", "dog", "游戏名", "10001", "20001", "30001"]:
            result = self.references.lookup(catalogs=["players"], terms=[term])
            self.assertEqual(result["matches"][0]["id"], "p1")
            self.assertEqual(result["matches"][0]["name"], "示例玩家74")
        self.assertEqual(result["matches"][0]["ids"]["steam_id"], ["2000000128"])

    def test_namespaces_prevent_using_game_id_as_qq(self):
        result = self.references.lookup(
            catalogs=["players"], terms=["20001"], namespace="qq"
        )
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["unmatched_terms"], ["20001"])
        self.assertEqual(result["term_resolution"][0]["status"], "unmatched")
        with self.assertRaises(ValueError):
            self.references.lookup(catalogs=["heroes"], namespace="qq")

    def test_name_lookup_explains_id_only_scope_and_preserves_ambiguity(self):
        result = self.references.lookup(catalogs=['players'], terms=['KK'], namespace='player_key')
        self.assertEqual(result['matches'], [])
        self.assertIn('省略 namespace', result['notice'])
        corrected = self.references.lookup(catalogs=['players'], terms=['KK'])
        self.assertEqual(corrected['term_resolution'][0]['status'], 'ambiguous')
        self.assertEqual(corrected['total_matches'], 3)

    def test_game_bindings_include_extra_accounts_without_borrowing_related_ids(self):
        data = values()
        data['players']['extra']['role_id'] = 30002
        data['sameuser']['p1'] = ['p1', 'extra', 'p2']
        references = ReferenceData(MANIFEST, data, source='fixture')
        self.assertEqual(references.game_identity_rows(), [
            {'player_key': 'p1', 'user_id': 20001, 'role_id': 30001},
            {'player_key': 'extra', 'user_id': 20002, 'role_id': 30002},
        ])
        for invalid in (True, 'abc', '3;SELECT 1', -1, 0, 2**63, [30002, 30003]):
            with self.subTest(invalid=invalid):
                data['players']['extra']['role_id'] = invalid
                rows = ReferenceData(MANIFEST, data, source='fixture').game_identity_rows()
                self.assertEqual([row['player_key'] for row in rows], ['p1'])
        data['players']['extra']['role_id'] = [30002, 30003]
        self.assertEqual(len(ReferenceData(MANIFEST, data, source='fixture').game_identity_rows()), 1)

    def test_collisions_and_account_relations_are_preserved(self):
        matches = self.references.lookup(
            catalogs=["players"], terms=["10002"], namespace="qq"
        )["matches"]
        self.assertEqual([item["id"] for item in matches], ["p2", "p3"])
        self.assertEqual(matches[0]["relations"]["same_person_accounts"], ["p3"])
        named = self.references.lookup(catalogs=["players"], terms=["KK"])
        self.assertEqual(named["total_matches"], 3)
        self.assertEqual(named["term_resolution"][0]["status"], "ambiguous")
        self.assertEqual(self.references.lookup(catalogs=["players"], terms=["dog"])["term_resolution"][0]["status"], "exact")
        self.assertEqual(self.references.lookup(catalogs=["players"], terms=["dog"], match="contains")["term_resolution"][0]["status"], "candidate")
        ranks = self.references.lookup(
            catalogs=["ranks"], terms=["50"], namespace="rank_score_base"
        )
        self.assertEqual(ranks["total_matches"], 2)
        expressions = self.references.lookup(catalogs=["expressions"], terms=["图书馆"])
        self.assertEqual(expressions["total_matches"], 2)

    def test_missing_qq_uses_main_account_and_exposes_binding_source(self):
        data = values()
        data["players"]["p3"]["qq_id"] = None
        references = ReferenceData(MANIFEST, data, source="fixture")
        player = references.lookup(catalogs=["players"], terms=["p3"])["matches"][0]
        self.assertEqual(player["ids"]["qq"], ["10002"])
        self.assertEqual(player["id_sources"], {"qq": "p2"})
        context = references.context()["catalogs"]["players"]
        projected = next(item for item in context if item["player_key"] == "p3")
        self.assertEqual(projected["qq"], ["10002"])
        self.assertEqual(projected["id_sources"], {"qq": "p2"})
        data["players"]["p3"]["qq_id"] = "10003"
        explicit = ReferenceData(MANIFEST, data, source="fixture").lookup(
            catalogs=["players"], terms=["p3"])["matches"][0]
        self.assertEqual(explicit["ids"]["qq"], ["10003"])
        self.assertNotIn("id_sources", explicit)

    def test_account_fallback_handles_chains_and_rejects_conflicts_cycles_and_siblings(self):
        self.assertEqual(account_id_binding("alt", {"main": "100"},
            {"main": ["main", "middle"], "middle": ["middle", "alt"]}), (["100"], "main"))
        for ids, groups in [
            ({"a": "100", "b": "200"}, {"a": ["alt"], "b": ["alt"]}),
            ({}, {"a": ["alt"], "alt": ["a"]}),
            ({"sibling": "100"}, {"main": ["alt", "sibling"]}),
        ]:
            with self.subTest(groups=groups):
                self.assertEqual(account_id_binding("alt", ids, groups), ([], None))

    def test_context_projection_and_catalogs_exclude_undeclared_fields(self):
        context = self.references.context()
        self.assertEqual(context["catalogs"]["players"][0]["qq"], ["10001"])
        serialized = json.dumps(context)
        self.assertNotIn("camp_user_id", serialized)
        self.assertNotIn("must-never", json.dumps(self.references.directory()))
        self.assertNotIn("must-never", json.dumps(self.references.lookup()))
        self.assertNotIn("heroes", context["catalogs"])

    def test_pagination_and_version_change_when_configuration_changes(self):
        first = self.references.lookup(catalogs=["players"], limit=2)
        second = self.references.lookup(
            catalogs=["players"], offset=first["next_offset"], limit=2
        )
        self.assertEqual(second["next_offset"], None)
        self.assertEqual(len(first["matches"] + second["matches"]), 4)
        changed = values()
        changed["players"]["p1"]["nickname"] = "新名"
        self.assertNotEqual(
            ReferenceData(MANIFEST, changed, source="fixture").version,
            self.references.version,
        )

    def test_remote_source_refreshes_without_opening_database(self):
        from glorybond.agent import remote_worker

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "static_variable.json"
            manifest = {**MANIFEST, "source": {"path": path.name, "format": "json"}}
            path.write_text(json.dumps(values()))
            with patch.dict(
                remote_worker.CONTEXT,
                {
                    "root": Path(directory),
                    "reference_class": ReferenceData,
                    "reference_manifest": manifest,
                },
            ):
                with patch.object(remote_worker, "db_connection") as connection:
                    before = remote_worker.reference_snapshot()
                    changed = values()
                    changed["players"]["p1"]["nickname"] = "修改后"
                    path.write_text(json.dumps(changed))
                    after = remote_worker.reference_snapshot()
                    self.assertNotEqual(
                        before["context"]["version"], after["context"]["version"]
                    )
                    connection.assert_not_called()


class ReferenceToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_lookup_and_dataset_share_same_reference_source(self):
        reference = ReferenceData(MANIFEST, values(), source="fixture")

        class Service:
            async def lookup_reference_data(self, args, ctx):
                return reference.lookup(**args)

        registry = ToolRegistry()
        register_application_tools(
            registry, service=Service(), catalogs={"references": reference.directory()}
        )

        async def emit(*args):
            return {}

        ctx = ToolContext(
            RunRequest(
                "昵称", "session", Principal("user", frozenset({"reference.read"}))
            ),
            emit,
        )
        ctx.disclosed.add("discover_tools")
        discovered = await execute(
            registry,
            {
                "function": {
                    "name": "discover_tools",
                    "arguments": json.dumps({"categories": ["references"]}),
                }
            },
            ctx,
        )
        self.assertTrue(discovered.ok)
        self.assertIn("lookup_reference_data", ctx.disclosed)
        lookup = await execute(
            registry,
            {
                "function": {
                    "name": "lookup_reference_data",
                    "arguments": json.dumps(
                        {"catalogs": ["players"], "terms": ["10001"], "namespace": "qq"}
                    ),
                }
            },
            ctx,
        )
        self.assertTrue(lookup.ok)
        dataset = ctx.resource(lookup.data["dataset_id"])
        self.assertEqual(dataset["rows"][0]["name"], "示例玩家74")
        self.assertEqual(dataset["rows"][0]["qq"], ["10001"])


if __name__ == "__main__":
    unittest.main()
