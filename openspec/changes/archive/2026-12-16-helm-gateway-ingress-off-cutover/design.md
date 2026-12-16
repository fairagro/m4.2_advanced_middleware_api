# Design

## Context

See `proposal.md` — Why. Explore lock-in for #741: **keep Ingress templates**; deliver in-repo docs/spec + Fairagro
Ingress-off values pattern. Live DNS/cert cutover and external Argo overlays are out of scope for this change.

## Goals / Non-Goals

**Goals:**

- Spec + operator docs state Gateway-preferred Fairagro path; Ingress retained but legacy for those hostnames.
- Documented values overlay: HTTPRoute + `clientTls`, `ingress.enabled: false`.
- NOTES no longer defer cutover to open #741; optional warning if both Ingress mTLS and Gateway client TLS are on.

**Non-Goals:**

- Deleting `templates/ingress.yaml` / CA secret path.
- Flipping chart **defaults** so Ingress cannot be enabled.
- Live cluster validation.

## Decisions

### 1. Keep Ingress templates (lock-in)

Leave Ingress feature flags and templates intact for `charts/test_deploy/values.yaml` minikube smoke. Fairagro cutover
is values-driven (`ingress.enabled: false`), not template deletion.

**Alternative:** remove Ingress now — rejected for this slice.

### 2. Overlay location

Add `charts/test_deploy/values-fairagro-gateway.yaml` (or extend an existing sibling) as the Ingress-off + Gateway
client TLS **pattern** for `helm template` / operator copy-paste. Keep `values-httproute.yaml` as general HTTPRoute
smoke (may leave Ingress unspecified/default false already).

**Alternative:** only document snippets in Markdown without a file — weaker; rejected.

### 3. Dual mTLS warning (NOTES only)

If `api.ingress.mtlsEnabled` and `api.httpRoute.clientTls.enabled` are both true, NOTES warn against dual optional
client TLS. No `fail` in templates (avoid breaking transitional deploys).

**Alternative:** hard fail — deferred unless operators ask.

### 4. Spec edit shape

MODIFIED `Dual-path with Ingress` and `Document dual-path and deploy constraints` under `helm-httproute` to encode
Fairagro recommendation + Ingress-off overlay scenario without removing independent feature flags.

## Risks / Trade-offs

- **[Risk]** External Argo still enables Ingress after merge → Mitigation: overlay + docs are the in-repo contract; live
  cutover tracked separately.
- **[Trade-off]** Dual-path remains technically possible → intentional (local smoke).

## Migration Plan

- Merge docs/overlay; operators point Fairagro release values at the pattern (or copy fields into Argo).
- Rollback: revert PR; Ingress templates unchanged so emergency Ingress-on remains possible.

## Open Questions

_None — Ingress templates kept; live cutover out of scope._
