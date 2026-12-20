# 7. Deployment view

## 7.1 Infrastructure

<!-- diagram: 07-deployment-1 -->
![7.1 Infrastructure](img/07-deployment-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart TB
  internet(["Internet"])
  lb["Hetzner LB lb11<br/>TCP passthrough + PROXY protocol"]

  subgraph hz["Hetzner Cloud · nbg1 · private net 10.0.1.0/24"]
    subgraph app1["app1 · cx43 · k3s control plane"]
      traefik["Traefik"]
      fe["frontend"]
      web["web pod"]
      apiw["api-worker ×2"]
      crawl["crawler-http ×2"]
    end
    subgraph db1["db1 · cx43 · taint helvex.io/role=database"]
      pg[("Postgres 16 (CNPG)<br/>instances: 1")]
      jobsdb["CronJobs: restore-point sync,<br/>weekly pg_dump"]
    end
    subgraph ml1["ml1 · cax21 ARM · taint workload=ml"]
      ml["ml-worker"]
    end
  end

  home["Home node (optional)<br/>label workload=ml<br/>joins via Tailscale"]
  s3[("Hetzner Object Storage<br/>pg-prod WAL + base backups,<br/>crawl, exports, models")]
  box[("Hetzner Storage Box<br/>weekly pg_dump via SFTP")]

  internet --> lb --> traefik
  traefik --> fe & web
  pg -->|WAL archive| s3
  jobsdb --> box
  home -.->|Tailscale subnet route| hz
```

</details>
<!-- /diagram -->

| Node | Type | Role | Single point of failure? |
|---|---|---|---|
| app1 | cx43 | K3s server, ingress, all app pods | **Yes**: no second K3s server |
| db1 | cx43 | Postgres only (tainted) | **Yes**: `instances: 1`, so recovery means a restore from S3 + WAL |
| ml1 / home node | cax21 ARM / home server | ML worker (`workload=ml`) | No: ML jobs pause and resume |

## 7.2 Pods and job routing

The pod → job-type mapping is generated from the Helm chart on every run, because it drifts:
**[generated/deployment.md](generated/deployment.md)**.

## 7.3 Delivery

| Trigger (commit message tag) | Effect |
|---|---|
| `[deploy-dev]` | Build and deploy to `helvex-dev` |
| `[deploy-prod]` | All images, full `helmfile apply` (infra + app), CRD bootstrap. The only path that writes the `pg-backup-meta` ConfigMap |
| `[deploy-app]` | All images, `helmfile apply --selector name=helvex` |
| `[deploy-all]` | Also used for full deploys. It does **not** update `pg-backup-meta` (see the backup lineage notes in ARCHITECTURE.md §14) |
| `[deploy-backend]` / `[deploy-frontend]` / `[deploy-ml]` / `[deploy-http]` | Build one image, `kubectl set image` on its deployment |

Prod tags only act on pushes to `main` or `prod_init`; `[deploy-dev]` acts on any branch except `agent/**`, `claude/**`, `copilot/**`, `renovate/**`. Bot and agent branches can therefore never deploy.

Env vars reach pods only through **both** a GitHub secret and a `--from-literal` line in `deploy-prod.yml`/`deploy-dev.yml`.
Migrations run in the app lifespan under a DB lock, so every pod can start safely.
