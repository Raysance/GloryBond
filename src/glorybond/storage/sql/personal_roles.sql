-- PostgreSQL 15+. Preserve old snapshots whose target role was not recorded.
-- The single ALTER is atomic. Do not drop referencing constraints or rewrite rows.
DO $migration$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE conrelid = 'hok.personal_snapshots'::regclass
                 AND conname = 'personal_snapshots_pkey' AND contype = 'p') THEN
        SET LOCAL lock_timeout = '3s';
        ALTER TABLE hok.personal_snapshots
            ADD CONSTRAINT personal_snapshots_role_unique
                UNIQUE NULLS NOT DISTINCT (snapshot_date, user_id, target_role_id),
            DROP CONSTRAINT personal_snapshots_pkey;
    END IF;
END
$migration$;
