-- Read-only. Finds CSV-export credit deductions that never produced an export job (arc42 §11 R14).
--
-- The broken GET /companies/export.csv (live from 2026-05-03, commit 6744dc5, until its removal) deducted credits,
-- then crashed before creating the job. The working POST /jobs/enqueue/csv-export creates a csv_export job within
-- moments of its deduction. Both write action_type='bulk_export_basic' with reference_id 'csv_export_user_<id>'.
-- A deduction with no csv_export job for the same user within ±2 minutes, and no refund, is a lost charge.
--
-- Run:  psql "$DATABASE_URL" -f scripts/sql/csv_export_lost_credits.sql
-- Nothing is changed. Refunds are a separate, explicit decision.

WITH deductions AS (
    SELECT t.id,
           t.org_id,
           t.created_at,
           -t.amount                                                        AS credits_lost,
           substring(t.reference_id from 'csv_export_user_(\d+)')::int      AS user_id
    FROM org_credit_transactions t
    WHERE t.type = 'deduction'
      AND t.action_type = 'bulk_export_basic'
      AND t.created_at >= TIMESTAMPTZ '2026-05-03'
),
unmatched AS (
    SELECT d.*
    FROM deductions d
    WHERE NOT EXISTS (
        SELECT 1 FROM job_runs j
        WHERE j.job_type = 'csv_export'
          AND j.user_id = d.user_id
          AND j.queued_at BETWEEN d.created_at - INTERVAL '2 minutes' AND d.created_at + INTERVAL '2 minutes'
    )
    AND NOT EXISTS (
        SELECT 1 FROM org_credit_transactions r
        WHERE r.type = 'refund'
          AND r.org_id = d.org_id
          AND r.action_type = 'bulk_export_basic'
          AND r.created_at BETWEEN d.created_at AND d.created_at + INTERVAL '1 day'
    )
)
-- Per organisation: what to refund.
SELECT u.org_id,
       o.name                AS org_name,
       count(*)              AS lost_exports,
       sum(u.credits_lost)   AS credits_lost,
       min(u.created_at)     AS first_seen,
       max(u.created_at)     AS last_seen,
       array_agg(DISTINCT u.user_id) AS user_ids
FROM unmatched u
JOIN organizations o ON o.id = u.org_id
GROUP BY u.org_id, o.name
ORDER BY credits_lost DESC;

-- Row-level detail (uncomment to see each lost charge):
-- SELECT * FROM unmatched ORDER BY created_at;
