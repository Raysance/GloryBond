CREATE SCHEMA IF NOT EXISTS hok;
CREATE TABLE IF NOT EXISTS hok.steam_playtime_snapshots (
    steam_id text NOT NULL,
    snapshot_date date NOT NULL,
    observed_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('ok', 'unavailable')),
    games jsonb NOT NULL,
    PRIMARY KEY (steam_id, snapshot_date),
    CHECK (jsonb_typeof(games) = 'object')
);
