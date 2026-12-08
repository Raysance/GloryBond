-- Private raw Camp reports, independent of model SQL grants and public artifacts.
CREATE TABLE IF NOT EXISTS hok.battle_analyses (
    game_seq bigint PRIMARY KEY CHECK (game_seq > 0),
    snapshot_date date NOT NULL,
    player_id text NOT NULL,
    game_server_id text NOT NULL,
    relay_server_id text NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL CHECK (status IN ('ok', 'empty')),
    payload jsonb NOT NULL
);
