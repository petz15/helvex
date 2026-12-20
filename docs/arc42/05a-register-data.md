# 5.3 Register data: Zefix, UID, SHAB/SOGC, SIMAP

Everything Helvex knows from official sources. This is the global master data that every other domain builds on.

<!-- diagram: 05a-register-data-1 -->
![5.3 Register data: Zefix, UID, SHAB/SOGC, SIMAP](img/05a-register-data-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart LR
  subgraph src["Sources (app/clients)"]
    zc["clients.zefix_client<br/>REST"]
    uc["uid_client<br/>SOAP V5"]
    sc["clients.shab_client<br/>HR pubs via Zefix"]
    sac["shab_archive_client<br/>shab.ch archive + PDFs"]
    smc["simap_client"]
    smac["simap_archive_client<br/>pre-2024"]
  end

  subgraph ing["services/ingestion"]
    zi["zefix_import<br/>bulk · detail · per-UID"]
    ui["uid_import<br/>dictionary sweep"]
    ic["incremental_classify<br/>classify new rows"]
  end

  subgraph regs["services/registry"]
    si["shab_import<br/>daily"]
    sai["shab_archive_import<br/>archive · stubs · old UIDs"]
    pre["sogc_preprocessor<br/>pub blobs → rows"]
    pex["sogc_person_extractor<br/>persons · roles · auditors"]
    res["sogc_entity_resolver<br/>bisher union-find"]
    simi["simap_import · simap_archive_import"]
  end

  companies[("companies")]
  sogc[("sogc_publications<br/>sogc_changes")]
  persons[("sogc_person_entities<br/>sogc_person_appearances<br/>sogc_corporate_roles<br/>sogc_auditors · sogc_person_flags")]
  simap[("simap_awards<br/>simap_award_vendors")]
  miss[("shab_old_uid_misses")]

  zc --> zi --> companies
  uc --> ui --> companies
  zi --> ic
  sc --> si --> sogc
  sac --> sai --> sogc
  sai --> miss
  sai -->|"shab_stub companies"| companies
  sogc --> pre --> pex --> persons
  persons --> res --> persons
  smc --> simi
  smac --> simi --> simap
  simap -.->|vendor UID| companies
```

</details>
<!-- /diagram -->

## Jobs

| Job type | What it does | Code |
|---|---|---|
| `bulk` | Canton-by-canton Zefix sweep that creates minimal `companies` rows. Resumable per canton | `zefix_jobs.handle_bulk` → `zefix_import` |
| `detail`, `initial` | Fetch Zefix detail (purpose, address) and geocode offline | `zefix_import`, `geocoding_pipeline` → `clients.geocoding_client` |
| `reextract_purpose`, `reextract_zefix_raw` | Re-derive fields from stored raw Zefix payloads without API calls | `zefix_jobs` |
| `uid_import` | Fill the register "gap" (sole traders, VAT-only) via UID SOAP: name-token sweep refined by PLZ and status. The API caps results at 30 per call | `uid_jobs` → `uid_import` |
| `uid_detail` | Fetch detail for UID-only companies | `uid_jobs` |
| `shab_daily`, `shab_backfill` | Import HR publications. A productive run auto-enqueues `sogc_preprocess` + `extract_sogc_persons` | `job_handlers/shab.py` → `shab_import` |
| `shab_archive` | Page through the shab.ch archive, download PDFs, upsert publications and changes | `job_handlers/shab_archive.py` → `shab_archive_import` |
| `link_sogc_stubs` | Attach publications to companies, and create `shab_stub` companies for unknown UIDs | `shab_archive_import` |
| `resolve_shab_old_uids`, `backfill_shab_old_uid_extraction` | Map pre-2011 register numbers to UIDs. Misses go to `shab_old_uid_misses` | `shab_archive_import` |
| `sogc_preprocess` | Explode publication blobs into `sogc_publications` + `sogc_changes` | `sogc_preprocessor` |
| `extract_sogc_persons` | Parse mutations into person appearances, corporate roles and auditors | `job_handlers/sogc_persons.py` → `sogc_person_extractor` |
| `resolve_bisher_links` | Union-find over `[bisher: …]` annotations to merge people across name changes | `job_handlers/sogc_entity_resolution.py` → `sogc_entity_resolver` |
| `repair_is_current` | Recompute the `is_current` flag on appearances | `job_handlers/sogc_repair.py` |
| `simap_daily`, `simap_backfill`, `simap_archive` | Import tender awards and vendors | `job_handlers/simap.py` → `simap_import`, `simap_archive_import` |

## Person identity model

`normalized_key = lastname | firstname | hometown` (NFKD-folded, hyphens folded to spaces). The Swiss Heimatort is
stable for life, which makes the key distinctive. Corrections never delete data:
- `appearance.entity_override_id` fixes a false merge.
- `entity.merged_into_id` fixes a false split, and all queries filter `merged_into_id IS NULL`.
- Users report issues into `sogc_person_flags`.

## API and UI

| Endpoint module | Serves | Frontend |
|---|---|---|
| `routes.persons` | Person search, network, appearances, auditors | `/app/people`, `/app/people/[id]` |
| `routes.simap` | Tender search and export | `/app/simap` |
| `companies.zefix` (`routes/companies/zefix.py`) | Live Zefix search and single-company import | `/app/collection` |
| `routes.search` | Global search across companies, persons and auditors. Also company semantic search over purpose embeddings (pgvector), proxied to the ml-worker; empty results if it's down | `/app/search` |

## Other modules

| Module | Role |
|---|---|
| `ingestion.collection` (`collection.py`) | Backward-compatibility facade that re-exports pipeline functions. Still imported by 10 modules, so new code should import the real modules |
| `incremental_classify` | Runs classification for newly imported companies, so new rows don't wait for a full re-run |
| `crud.collection_run` | Bookkeeping in `collection_runs` for import runs |
| `run_collector` (`app/run_collector.py`) | CLI entrypoint that runs `bulk`, `batch` and `initial` outside HTTP |
