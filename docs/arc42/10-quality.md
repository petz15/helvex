# 10. Quality requirements

## Quality tree

<!-- diagram: 10-quality-1 -->
![Quality tree](img/10-quality-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart LR
  q["Quality"] --> c["Correctness"] & s["Scalability"] & o["Operability"] & t["Tenant isolation"] & k["Cost control"]
  c --> c1["Website attribution is evidence-based"]
  c --> c2["NOGA confidence is exposed, and low confidence is re-run"]
  s --> s1["Jobs batch over 700k rows within pod memory"]
  s --> s2["List and filter queries stay interactive"]
  o --> o1["A dead pod never loses a job"]
  o --> o2["Restore from S3 after node loss"]
  t --> t1["Org A's rescore never changes org B's view"]
  k --> k1["Paid calls are metered before they happen"]
```

</details>
<!-- /diagram -->

## Scenarios

| # | Scenario | Expected response | Verified by |
|---|---|---|---|
| Q1 | A worker pod is killed mid-job | Within ~5 min the recovery sweep re-queues the job, and it resumes from its cursor | heartbeat + `requeue_interrupted_jobs` |
| Q2 | A deploy sends SIGTERM to a worker | Jobs pause at the next checkpoint (`pause_reason='shutdown'`) inside the 60 s grace period and auto-resume | `request_shutdown`, `terminationGracePeriodSeconds` |
| Q3 | Two pods poll at the same moment | Each job is claimed by exactly one pod | single-statement claim |
| Q4 | A user starts the same job twice | The second request returns the existing job, with no second charge | `dedup_key` + partial unique index |
| Q5 | `web_crawl_http` runs at full concurrency | Pod stays under its 2 Gi limit | memory budget notes in `values.yaml` |
| Q6 | Org A changes its scoring weights and rescores | Org B's scores and list order are unchanged | `company_score` per scope (map/CSV still pending) |
| Q7 | A malicious site serves a decompression bomb or points at internal IPs | Fetch is aborted, and no internal request is made | `tests/test_crawler_decompression_bomb.py`, `tests/test_crawler_ssrf.py` |
| Q8 | The DB node is lost | Restore from the S3 base backup + WAL, with no data loss but downtime | CNPG backup lineage, see RUNBOOK |
| Q9 | A new job type is registered | It is routed to some pod | `tests/test_job_whitelists.py` (CI), plus the viewer's Jobs tab |
