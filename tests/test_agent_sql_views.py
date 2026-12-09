"""Semantic queries retain identity/cardinality across query shapes and hosts."""

import json
import re
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from sqlglot import exp, parse_one

from glorybond.agent import remote_worker as worker


DEFINITIONS = json.loads((Path(__file__).parents[1] / 'resources/agent/hok_sql/views.json').read_text())


class SemanticCompilerTests(unittest.TestCase):
    def test_cross_relation_team_counts_apply_scope_before_aggregation(self):
        from glorybond.agent.tools import sql_validation as validation
        validate_readonly_sql = validation.validate_readonly_sql
        root = Path(__file__).parents[1]
        catalog = json.loads((root / 'resources/agent/hok_sql/catalog.json').read_text())
        db = sqlite3.connect(':memory:'); self.addCleanup(db.close)
        db.execute("ATTACH DATABASE ':memory:' AS hok")
        db.execute('CREATE TABLE hok.battles (player_key TEXT, game_seq INTEGER, result TEXT, is_official BOOLEAN, game_time_epoch INTEGER)')
        db.execute('CREATE TABLE hok.roster (player_key TEXT, game_seq INTEGER, relation TEXT, participant_player_key TEXT, is_official BOOLEAN, game_time_epoch INTEGER)')
        for seq, result, official in [(1, '胜利', True), (2, '失败', True), (3, None, True), (4, '胜利', False)]:
            for player in ('anchor', 'another'):
                db.execute('INSERT INTO hok.battles VALUES (?,?,?,?,?)', (player, seq, result, official, seq))
                for member in (['member1'] if seq == 2 else ['member1', 'member2']):
                    db.execute('INSERT INTO hok.roster VALUES (?,?,?,?,?,?)',
                               (player, seq, 'teammate', member, official, seq))
        sql = """WITH teams AS (
          SELECT player_key, game_seq, COUNT(DISTINCT participant_player_key) AS overlap
          FROM hok.chat_player_battle_roster
          WHERE relation='teammate' AND participant_player_key IN ('member1','member2')
          GROUP BY player_key,game_seq
        ) SELECT t.overlap, COUNT(*) AS total_games,
          COUNT(*) FILTER (WHERE b.result IN ('胜利','失败')) AS known_games,
          COUNT(*) FILTER (WHERE b.result='胜利') AS wins
          FROM hok.chat_player_battles b JOIN teams t
          ON t.player_key=b.player_key AND t.game_seq=b.game_seq
          WHERE b.player_key='anchor' GROUP BY t.overlap ORDER BY t.overlap"""
        normalized = validate_readonly_sql(sql, allowed_tables=catalog['tables'], schema_name='hok',
            one_relation_per_query=catalog['query_contract']['one_relation_per_query'])
        definitions = {'chat_player_battles': 'SELECT * FROM hok.battles',
                       'chat_player_battle_roster': 'SELECT * FROM hok.roster'}
        with patch.dict(worker.CONTEXT, {'definitions': definitions, 'catalogs': {'hok_sql': catalog},
                                        'validation': validation.__dict__}, clear=True):
            expanded = worker.expand_semantic_views(normalized, {'mode': 'official', 'time_basis': 'calendar',
                'start_at': None, 'end_at': None, 'as_of': None})
        self.assertEqual(db.execute(parse_one(expanded, read='postgres').sql(dialect='sqlite')).fetchall(),
                         [(1, 1, 1, 0), (2, 2, 1, 1)])

    def test_fact_pushdown_preserves_results_and_all_consumers(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute("ATTACH DATABASE ':memory:' AS hok")
        db.execute('CREATE TABLE hok.saved_facts (player_key TEXT, game_seq INTEGER)')
        db.executemany('INSERT INTO hok.saved_facts VALUES (?,?)',
                       [('a', 1), ('b', 1), ('c', 2), (None, 2)])
        definitions = {
            'chat_player_battle_facts': 'SELECT * FROM hok.saved_facts',
            'chat_player_battle_source': 'SELECT * FROM hok.chat_player_battle_facts',
            'chat_player_battles': 'SELECT * FROM hok.chat_player_battle_source',
            'chat_player_equipment': 'SELECT * FROM hok.chat_player_battle_source',
            'chat_player_battle_roster':
                'SELECT battle.player_key, battle.game_seq, tracked.player_key AS participant_player_key '
                'FROM hok.chat_player_battle_source battle JOIN hok.chat_player_battle_source tracked '
                'ON tracked.game_seq=battle.game_seq',
            'chat_power_activity': 'SELECT * FROM hok.chat_player_battle_facts',
            'future_consumer': 'SELECT * FROM hok.chat_power_activity',
        }
        for name, definition in definitions.items():
            db.execute(f'CREATE VIEW hok.{name} AS {definition}')
        all_players = {None, 'a', 'b', 'c'}
        cases = [
            ("SELECT * FROM hok.chat_player_battles WHERE player_key='a'", {'a'}),
            ("SELECT * FROM hok.chat_player_battles WHERE 'a'=player_key", {'a'}),
            ("SELECT * FROM hok.chat_player_equipment WHERE player_key IN ('a','b')", {'a', 'b'}),
            ("SELECT a.player_key,b.player_key FROM hok.chat_player_battles a "
             "JOIN hok.chat_player_equipment b ON a.game_seq=b.game_seq "
             "WHERE a.player_key='a' AND b.player_key='b'", {'a', 'b'}),
            ("SELECT a.player_key,b.player_key FROM hok.chat_player_battles a "
             "JOIN hok.chat_player_battles b ON a.game_seq=b.game_seq "
             "WHERE a.player_key='a' AND b.player_key IN ('a','b')", {'a', 'b'}),
            ("SELECT a.player_key,b.player_key FROM hok.chat_player_battles a "
             "JOIN hok.chat_player_equipment b ON a.game_seq=b.game_seq "
             "WHERE a.player_key='a'", all_players),
            ("WITH mine AS (SELECT * FROM hok.chat_player_battles WHERE player_key='a') "
             "SELECT * FROM mine", {'a'}),
            ("WITH everyone AS (SELECT * FROM hok.chat_player_battles) "
             "SELECT * FROM everyone WHERE player_key='a'", all_players),
            ("SELECT * FROM hok.chat_player_battles WHERE player_key='a' OR game_seq=2", all_players),
            ("SELECT * FROM hok.chat_player_battles WHERE player_key IS NULL", all_players),
            ("SELECT * FROM hok.chat_player_battles WHERE player_key IN (SELECT 'a')", all_players),
            ("SELECT * FROM hok.chat_player_battle_roster WHERE player_key='a'", all_players),
            ("SELECT b.player_key,r.participant_player_key FROM hok.chat_player_battles b "
             "JOIN hok.chat_player_battle_roster r ON r.game_seq=b.game_seq "
             "WHERE b.player_key='a' AND r.player_key='a'", all_players),
            ("SELECT b.player_key,f.player_key FROM hok.chat_player_battles b "
             "JOIN hok.future_consumer f ON f.game_seq=b.game_seq WHERE b.player_key='a'", all_players),
        ]
        with patch.dict(worker.CONTEXT, {'definitions': definitions}, clear=True):
            for sql, expected_players in cases:
                with self.subTest(sql=sql):
                    compiled = parse_one(worker.expand_semantic_views(sql), read='postgres')
                    expected = db.execute(sql).fetchall()
                    actual = db.execute(compiled.sql(dialect='sqlite')).fetchall()
                    self.assertCountEqual(actual, expected)
                    facts = next(cte for cte in compiled.args['with_'].expressions
                                 if cte.alias == '__agent_view_chat_player_battle_facts')
                    self.assertIs(facts.args['materialized'], True)
                    # Inspect the materialized relation's actual rows: filtering
                    # only the final answer leaves the expensive full input here.
                    materialized = exp.select('player_key').from_(facts.alias)
                    materialized.set('with_', compiled.args['with_'].copy())
                    players = {row[0] for row in db.execute(materialized.sql(dialect='sqlite'))}
                    self.assertEqual(players, expected_players)

    def test_shared_player_filter_requires_every_reference_to_be_bounded(self):
        name = 'chat_player_battle_roster'
        definition = "SELECT 'a' AS player_key, 1 AS game_seq UNION ALL SELECT 'b', 1"
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        queries = [
            ("SELECT a.player_key,b.player_key FROM hok.chat_player_battle_roster a "
             "JOIN hok.chat_player_battle_roster b ON a.game_seq=b.game_seq "
             "WHERE a.player_key='a' AND b.player_key='b'", [('a', 'b')], True),
            ("SELECT a.player_key,b.player_key FROM hok.chat_player_battle_roster a "
             "JOIN hok.chat_player_battle_roster b ON a.game_seq=b.game_seq "
             "WHERE a.player_key='a'", [('a', 'a'), ('a', 'b')], False),
            ("SELECT player_key FROM hok.chat_player_battle_roster WHERE player_key='a' OR game_seq=1",
             [('a',), ('b',)], False),
            ("WITH mine AS (SELECT game_seq FROM hok.chat_player_battle_roster WHERE player_key='a') "
             "SELECT b.player_key FROM hok.chat_player_battle_roster b JOIN mine ON mine.game_seq=b.game_seq "
             "WHERE b.player_key='b'", [('b',)], True),
        ]
        with patch.dict(worker.CONTEXT, {'definitions': {name: definition}}, clear=True):
            for sql, expected, narrowed in queries:
                with self.subTest(sql=sql):
                    compiled = worker.expand_semantic_views(sql)
                    self.assertEqual('selected_players' in compiled, narrowed)
                    self.assertEqual(db.execute(parse_one(compiled, read='postgres').sql(dialect='sqlite')).fetchall(), expected)

    def test_latest_keys_remain_narrow_and_preserve_snapshot_precedence(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.create_function('REGEXP', 2, lambda pattern, value: None if value is None else bool(re.search(pattern, value)))
        db.create_function('REGEXP_I_LIKE', 2, lambda value, pattern: None if value is None else bool(re.search(pattern, value, re.I)))
        db.execute("ATTACH DATABASE ':memory:' AS hok")
        tree = parse_one(DEFINITIONS['chat_battle_record_keys'], read='postgres')
        columns = sorted({c.name for c in tree.find_all(exp.Column)})
        self.assertFalse({'payload', 'params', 'others'} & set(columns))
        db.execute('CREATE TABLE hok.battle_records (' + ','.join(c+' TEXT' for c in columns) + ')')
        for date, mode, epoch in [('2026-01-01', '排位赛', '1'), ('2026-01-02', '娱乐', '2')]:
            values = dict.fromkeys(columns)
            values.update(snapshot_date=date, player_key='member', game_seq='1', player_index='0', detail_index='0',
                          map_name=mode, game_time_epoch=epoch)
            db.execute('INSERT INTO hok.battle_records VALUES ('+','.join('?' for _ in columns)+')', list(values.values()))
        rows = db.execute(tree.sql(dialect='sqlite')).fetchall()
        names = tree.named_selects
        self.assertEqual(len(rows), 1)
        self.assertEqual(dict(zip(names, rows[0]))['snapshot_date'], '2026-01-02')
        self.assertEqual(dict(zip(names, rows[0]))['is_official'], 0)
        facts = parse_one(DEFINITIONS['chat_player_battle_facts'], read='postgres')
        self.assertFalse({'record_payload', 'participant_payload', 'battle_payload', 'params', 'others'} & set(facts.named_selects))

    def test_qualified_columns_and_explicit_aliases_keep_resolving_after_expansion(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        for sql in ('SELECT items.id FROM hok.items', 'SELECT hok.items.id FROM hok.items',
                    'SELECT chosen.id FROM hok.items AS chosen'):
            with self.subTest(sql=sql), patch.dict(worker.CONTEXT, {'definitions': {'items': 'SELECT 7 AS id'}}, clear=True):
                compiled = worker.expand_semantic_views(sql)
                self.assertEqual(db.execute(parse_one(compiled, read='postgres').sql(dialect='sqlite')).fetchall(), [(7,)])

    def test_definition_version_does_not_depend_on_installed_views_or_user_cte_names(self):
        definitions = {'items': 'SELECT id FROM hok.storage'}
        sql = ('WITH __agent_view_items AS (SELECT 99 AS id), items AS (SELECT 88 AS id) '
               'SELECT items.id FROM hok.items JOIN __agent_view_items AS other ON items.id=other.id')
        results = []
        for installed in (set(), {'items'}):
            with patch.dict(worker.CONTEXT, {'definitions': definitions, 'views': installed}, clear=True):
                results.append(worker.expand_semantic_views(sql))
        self.assertEqual(results[0], results[1])
        tree = parse_one(results[0], read='postgres')
        names = [cte.alias for cte in tree.args['with_'].expressions]
        self.assertEqual(len(names), len(set(names)))
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute("ATTACH DATABASE ':memory:' AS hok")
        db.execute('CREATE TABLE hok.storage (id INTEGER)')
        db.execute('INSERT INTO hok.storage VALUES (99)')
        self.assertEqual(db.execute(tree.sql(dialect='sqlite')).fetchall(), [(99,)])


class RosterSemanticsTests(unittest.TestCase):
    def test_boolean_mvp_flags_are_typed_and_unknown_values_stay_unknown(self):
        catalog = json.loads((Path(__file__).parents[1] / 'resources/agent/hok_sql/catalog.json').read_text())
        columns = [name for name in catalog['tables']['chat_player_battles']['columns'] if name != 'is_mvp']
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute("ATTACH DATABASE ':memory:' AS hok")
        db.execute('CREATE TABLE hok.chat_player_battle_source (' + ','.join(name+' TEXT' for name in columns) + ')')
        for value in (True, False, 1, 0, 'true', 'false', None, 'unknown'):
            row = {name: None for name in columns}
            row['participant_payload'] = json.dumps({'battleStats': {'mvp': value}})
            db.execute('INSERT INTO hok.chat_player_battle_source VALUES (' + ','.join('?' for _ in columns) + ')',
                       [row[name] for name in columns])
        sql = parse_one(DEFINITIONS['chat_player_battles'], read='postgres').sql(dialect='sqlite')
        rows = db.execute('SELECT is_mvp FROM ('+sql+')').fetchall()
        self.assertEqual([row[0] for row in rows], [1, 0, 1, 0, 1, 0, None, None])

    def test_multiple_perspectives_aliases_unknown_roles_and_null_camps_keep_their_meaning(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute("ATTACH DATABASE ':memory:' AS hok")
        db.execute('''CREATE TABLE hok.chat_player_battle_source (
            snapshot_date TEXT, player_key TEXT, game_seq INTEGER, game_time_epoch INTEGER, game_start_time_epoch INTEGER,
            hero_name TEXT, map_name TEXT, map_type INTEGER, is_official BOOLEAN,
            result TEXT, game_grade NUMERIC, player_camp TEXT, role_id INTEGER,
            participant_index INTEGER, record_source TEXT)''')
        db.execute('''CREATE TABLE hok.battle_participants (
            game_seq INTEGER, role_id INTEGER, camp TEXT, participant_index INTEGER,
            role_name TEXT, hero_id INTEGER, hero_name TEXT, kill_count INTEGER,
            death_count INTEGER, assist_count INTEGER, game_grade NUMERIC, gold INTEGER, payload TEXT)''')
        # Two tracked names share a role; insertion order must not pick its identity.
        perspectives = [('z_alias', 10, 'blue'), ('a_alias', 10, 'blue'),
                        ('red_player', 20, 'red'), ('unknown_role', None, None)]
        participants = [(10, 'blue'), (20, 'red'), (30, 'blue'), (None, None)]
        for game in range(1, 5):
            for name, role, camp in perspectives:
                index = next((i for i, (r, _) in enumerate(participants) if r == role), None) if role is not None else None
                db.execute('INSERT INTO hok.chat_player_battle_source VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           ('2026-01-01', name, game, game, game, '本人英雄', '排位', 1, True, '胜利', 8, camp, role, index, 'battle_record'))
            for index, (role, camp) in enumerate(participants):
                db.execute('INSERT INTO hok.battle_participants VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (game, role, camp, index, '参赛者', index, '英雄', 1, 1, 1, 8, 100, '{}'))
        sql = parse_one(DEFINITIONS['chat_player_battle_roster'], read='postgres').sql(dialect='sqlite')
        rows = db.execute(sql).fetchall()
        self.assertEqual(len(rows), 4 * len(perspectives) * len(participants))
        for row in rows:
            role, camp = participants[row['participant_index']]
            viewer_role, viewer_camp = next((r, c) for name, r, c in perspectives if name == row['player_key'])
            expected = 'self' if role is not None and role == viewer_role else 'teammate' if camp == viewer_camp else 'opponent'
            self.assertEqual(row['relation'], expected)
            self.assertEqual(row['participant_player_key'], {10: 'a_alias', 20: 'red_player'}.get(role))
            self.assertEqual((row['player_result'], row['player_game_grade']), ('胜利', 8))


if __name__ == '__main__':
    unittest.main()
