# 5.5 ML and classification: language, embeddings, NOGA, clusters

Runs on the ml-worker (ML image with sentence-transformers and spaCy). Everything is offline and CPU-only.

<!-- diagram: 05c-ml-classification-1 -->
![5.5 ML and classification: language, embeddings, NOGA, clusters](img/05c-ml-classification-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart LR
  purpose["companies.purpose<br/>(+ web about/services text)"]

  subgraph clean["Clean text"]
    lang["language_detection<br/>lingua → purpose_language"]
    bp["boilerplate_analysis<br/>seed + auto patterns"]
    bs["boilerplate_semantic<br/>embedding-similarity strip"]
    sw["stopword_discovery"]
  end

  subgraph embed["Embed"]
    emb["embeddings<br/>multilingual mpnet (768-d)"]
    cep["company_embedding_pipeline"]
  end

  subgraph classify["Classify"]
    noga["noga<br/>hybrid: 60 % pgvector + 40 % tokens"]
    np["noga_pipeline<br/>bulk runner"]
    nl["noga_lookup<br/>hierarchy, no deps"]
  end

  subgraph cluster["Cluster"]
    cl["cluster_pipeline<br/>TF-IDF K-Means · HDBSCAN"]
  end

  t_emb[("company_embeddings<br/>NOGA embeddings (pgvector)")]
  t_cl[("company_tfidf_clusters<br/>cluster_registry<br/>company_purpose_keywords")]
  t_bp[("boilerplate_patterns<br/>boilerplate_candidates<br/>tfidf_stopwords")]
  s3[("S3 models bucket")]

  purpose --> lang --> bp --> bs --> emb
  sw --> t_bp
  bp --> t_bp
  emb --> cep --> t_emb
  t_emb --> noga
  np --> noga
  nl --> noga
  noga -->|noga_code, confidence| purpose
  purpose --> cl --> t_cl
  cl --> s3
```

</details>
<!-- /diagram -->

## Jobs

| Job type | What it does |
|---|---|
| `build_noga_embeddings` | One-time embedding of every NOGA category in DE/FR/IT/EN into pgvector |
| `detect_language_bulk` | Set `purpose_language` |
| `strip_purpose_semantic` | Remove legal boilerplate from purposes by embedding similarity |
| `embed_purpose_full`, `embed_purpose_clean` | Company purpose embeddings, raw and cleaned |
| `reclassify_noga` | Hybrid classifier, matched against same-language NOGA texts. Writes code, confidence and path |
| `reclassify_low_conf_noga` | Re-run below a confidence threshold (default 0.80) |
| `noga_v2_explain` | Explain one company's NOGA candidates (company page) |
| `enrich_web_purpose_sim` | Similarity between website text and register purpose (an identity signal) |
| `tfidf_kmeans_cluster`, `cluster_analysis` | Build and analyse purpose clusters |
| `recompute_keywords`, `reextract_keywords` | Purpose keyword extraction and links |
| `discover_stopwords`, `analyze_boilerplate` | Grow the stopword and boilerplate lists from the corpus |

Handlers: `job_handlers/noga.py`, `job_handlers/clustering.py`, `job_handlers/stopwords.py`.

## Modules

| Module | Role |
|---|---|
| `ml.embeddings` | Shared embedding backbone (model load, batching) |
| `company_embedding_pipeline` | Batch purpose embeddings into `company_embeddings` |
| `ml.noga` | Classifier core (vector + token scoring, ancestry) |
| `noga_pipeline` | Bulk classification over keyset pages |
| `noga_lookup` | NOGA hierarchy loader, safe to import from any layer (`crud.company` uses it) |
| `language_detection` | lingua wrapper, restricted to DE/FR/IT/EN |
| `boilerplate_analysis`, `boilerplate_semantic` | Pattern and semantic purpose cleaning |
| `stopword_discovery` | Automated stopword and boilerplate discovery |
| `cluster_pipeline` | TF-IDF, K-Means, HDBSCAN and semantic clustering. Models stored in S3 |
| `_pipeline_utils` | Small shared helpers |
| `crud.cluster_registry`, `crud.boilerplate` | Cluster registry and boilerplate CRUD. `routes.clusters` exposes the registry to superadmins |

## UI

`/app/noga` (NOGA browser), `/app/categories`, `/app/explorer` (segments and clusters), `/app/admin/clusters`.
