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

-- Pending work is created only by an explicit daily batch, never a history scan.
CREATE TABLE IF NOT EXISTS hok.battle_analysis_queue (
    game_seq bigint PRIMARY KEY CHECK (game_seq > 0),
    snapshot_date date NOT NULL,
    player_id text NOT NULL,
    game_server_id text NOT NULL,
    relay_server_id text NOT NULL,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempted_at timestamptz,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'failed')),
    error_type text,
    error_code text
);
CREATE INDEX IF NOT EXISTS battle_analysis_queue_pending_idx
    ON hok.battle_analysis_queue (queued_at, game_seq) WHERE status = 'pending';

-- Only newly enqueued matches have the original wire value. Never infer it for old jobs.
ALTER TABLE hok.battle_analysis_queue ADD COLUMN IF NOT EXISTS request_game_seq text;

-- A single durable cooldown is shared by scheduler instances and restarts.
CREATE TABLE IF NOT EXISTS hok.battle_analysis_pacing (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    next_attempt_at timestamptz NOT NULL DEFAULT '-infinity'
);
INSERT INTO hok.battle_analysis_pacing (singleton) VALUES (true) ON CONFLICT DO NOTHING;
ALTER TABLE hok.battle_analysis_pacing
    ADD COLUMN IF NOT EXISTS active_snapshot_date date,
    ADD COLUMN IF NOT EXISTS busy_count integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS paused_code text;
