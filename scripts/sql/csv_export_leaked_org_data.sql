-- Read-only. Finds org-private data that the CSV export copied into the shared `companies` table (arc42 §11 R18).
--
-- Until the fix, an export with an org saved that org's review status, contact data and tags on `companies`.
-- Orgs without a value of their own for a company see those shared values.
-- The result has counts and organisation names only, no contact data.
--
-- Run:  psql "$DATABASE_URL" -f scripts/sql/csv_export_leaked_org_data.sql
-- Nothing is changed. Cleaning up is a separate, explicit decision.
--
-- How to read it:
--   1. All zeros: nothing leaked. `with_contact_data` is the strongest sign, because bulk edits never write it.
--   2. Whose data it is: the shared value equals the org's own value. The org that got the data from before
--      multi-tenancy (migration 0030) also matches without a leak. Two orgs with the same value both match.
--      Job history may have been pruned, so `exports_on_record` = 0 does not prove that there was no export.
--   3. Shared values that match no org: old data, bulk edits, or a value the org changed after its export.

BEGIN READ ONLY;
SET LOCAL statement_timeout = '2min';

\echo '1. Companies with org-private fields filled in the shared table'
SELECT (SELECT count(*) FROM organizations)                                   AS organisations,
       count(*)                                                               AS companies_affected,
       count(*) FILTER (WHERE coalesce(contact_name, contact_email, contact_phone) IS NOT NULL) AS with_contact_data,
       count(*) FILTER (WHERE review_status IS NOT NULL OR contact_status IS NOT NULL)          AS with_status,
       count(*) FILTER (WHERE tags IS NOT NULL)                               AS with_tags
FROM companies
WHERE coalesce(contact_name, contact_email, contact_phone, review_status, contact_status, tags) IS NOT NULL;

\echo '2. Whose data it is'
WITH matches AS (
    SELECT s.org_id,
           coalesce(c.contact_name = s.contact_name, false)
               OR coalesce(c.contact_email = s.contact_email, false)
               OR coalesce(c.contact_phone = s.contact_phone, false)          AS contact,
           coalesce(c.review_status = s.review_status, false)
               OR coalesce(c.contact_status = s.contact_status, false)        AS status,
           coalesce(c.tags = s.tags, false)                                   AS tags
    FROM org_company_state s
    JOIN companies c ON c.id = s.company_id
)
SELECT m.org_id,
       o.name                                                                 AS org_name,
       count(*)                                                               AS companies,
       count(*) FILTER (WHERE m.contact)                                      AS with_contact_data,
       count(*) FILTER (WHERE m.status)                                       AS with_status,
       count(*) FILTER (WHERE m.tags)                                         AS with_tags,
       (SELECT count(*) FROM job_runs j
         WHERE j.job_type = 'csv_export' AND j.org_id = m.org_id AND j.started_at IS NOT NULL) AS exports_on_record
FROM matches m
JOIN organizations o ON o.id = m.org_id
WHERE m.contact OR m.status OR m.tags
GROUP BY m.org_id, o.name
ORDER BY with_contact_data DESC, companies DESC;

\echo '3. Companies whose shared values match no organisation'
SELECT count(*) AS companies
FROM companies c
WHERE coalesce(c.contact_name, c.contact_email, c.contact_phone, c.review_status, c.contact_status, c.tags) IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM org_company_state s
      WHERE s.company_id = c.id
        AND (c.contact_name = s.contact_name OR c.contact_email = s.contact_email OR c.contact_phone = s.contact_phone
             OR c.review_status = s.review_status OR c.contact_status = s.contact_status OR c.tags = s.tags)
  );

ROLLBACK;
