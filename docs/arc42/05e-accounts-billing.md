# 5.7 Accounts, organisations, billing and notifications

<!-- diagram: 05e-accounts-billing-1 -->
![5.7 Accounts, organisations, billing and notifications](img/05e-accounts-billing-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart LR
  subgraph identity["Identity"]
    auth["auth<br/>cookie + JWT, auth_gate"]
    deps["api.deps<br/>org context, roles"]
    rl["rate_limit<br/>IP + user limits"]
    sec["crud.security_event<br/>anomaly flags, throttle"]
  end

  subgraph orgs["Organisations"]
    r_orgs["routes.orgs<br/>create · switch · leave"]
    r_ws["workspace: org · members ·<br/>company_state"]
    r_inv["routes.invites"]
  end

  subgraph bill["Billing (services/billing)"]
    cr["credits<br/>ledger, check_and_deduct"]
    ti["tiers<br/>feature gates"]
    pay["payments facade →<br/>worldline_provider · pricing ·<br/>transactions"]
    ptx["payment_transactions<br/>audit + validation"]
    ren["billing_renewal<br/>nightly recurring"]
    adr["billing_addresses"]
  end

  subgraph notif["Notifications"]
    em["email<br/>SMTP STARTTLS"]
    sva["saved_view_alerts"]
    act["activity<br/>activity_log"]
  end

  t_u[("users · oauth_accounts")]
  t_o[("organizations · org_members")]
  t_b[("billing_tiers · org_credit_transactions ·<br/>payment_transactions · org_payment_methods")]
  t_l[("audit_log · activity_log · security_events")]
  t_v[("user_views · notes")]

  auth --> t_u
  deps --> t_o
  r_orgs & r_ws & r_inv --> t_o
  cr & ti & pay & ptx & ren --> t_b
  sva --> t_v
  sva --> em
  act --> t_l
  sec --> t_l
```

</details>
<!-- /diagram -->

## Authentication

| Piece | Where |
|---|---|
| Session cookie (itsdangerous, 8 h sliding) and JWT bearer (HS256) | `app/auth.py` |
| Login, register, email verification, password reset, Google/LinkedIn OAuth | `routes.auth`, `crud.user`, `oauth_accounts` |
| Org-scoped dependencies (current org, member/admin checks) | `api.deps` |
| Org settings, members and invites (routes) | `workspace.org`, `workspace.members`, `workspace._shared`, `routes.invites` |
| Rate limiting and anomaly throttling | `services/jobs/rate_limit.py`, `security_events` |
| Admin CLI | `app/create_admin.py` |
| Public pages | `/login`, `/register`, `/verify-email`, `/forgot-password`, `/reset-password`, `/confirm-email-change`, `/accept-invite` |

## Billing

| Concern | Module | Notes |
|---|---|---|
| Credit ledger | `billing.credits` | 1 credit = 0.0001 CHF. Every change is a row in `org_credit_transactions` with before/after balances |
| Feature gates | `billing.tiers` | `billing_tiers`. Tier bonus credits on top-up |
| Provider | `billing.payments` facade → `payments.worldline_provider`, `payments.pricing`, `payments.transactions`, `payments._types` | Saferpay Initialize/Authorize/Capture, aliases, recurring `AuthorizeReferenced` |
| Audit trail | `services.billing.payment_transactions` (module) | Validates and logs every provider call into `payment_transactions` |
| Renewals | `billing_renewal` | Nightly `billing_renewal` job, enqueued by the billing scheduler on every pod ([§6.4](06-runtime.md#64-scheduled-work)) |
| Routes | `billing.checkout`, `billing.subscription`, `billing.info`, `billing.webhooks`, `billing._shared` | `worldline_return` in `billing.webhooks` is the most complex function in the codebase |
| UI | `/app/billing`, `/app/pricing`, `/app/payment`, `/app/addresses`, `/app/admin/billing`, `/app/admin/credits`, `/app/dev/billing` | |

Payment flows A–E are in `docs/payment-flows.md`. Flow B is drawn in [§6.3](06-runtime.md#63-credit-top-up).

## Notifications and history

| Module | Role |
|---|---|
| `notifications.email` | Verification, password reset, job-done and alert mails |
| `saved_view_alerts` (service) | For each alert-enabled `user_views` row, email when new companies match. Job type `saved_view_alerts` (currently **unscheduled**, see [§11](11-risks.md)) |
| `notifications.activity` | Writes `activity_log`. Shown at `/app/admin/activity` |
| `crud.audit_log` | Security-relevant admin actions in `audit_log` |
| `routes.views`, `routes.notes` | Saved views (`user_views`) and company notes (`notes`, `crud.note`) |
