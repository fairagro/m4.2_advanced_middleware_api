# Proposal

## Why

A1 (#738 / PR #742) landed chart `HTTPRoute` + optional Gateway `clientTls` (`SnippetsFilter`) while Ingress stayed
independently available. Fairagro production still needs an **Ingress-off** cutover story: document Gateway as the
Fairagro path for optional client TLS, supply a values pattern with Ingress disabled, and stop pointing operators at
Ingress mTLS for `*.fairagro.net`. Live DNS/cluster cutover remains outside this repo slice (#741).

## What Changes

- Update `openspec/specs/helm-httproute` operator contract: Gateway owns optional client TLS for Fairagro-style deploys;
  Ingress remains available for local smoke / legacy but is marked legacy for Fairagro hostnames (templates **kept** —
  lock-in).
- Update chart `NOTES.txt` and `docs/helmchart_related.md` accordingly (no longer “cutover is open #741”).
- Add a documented values overlay (Fairagro Ingress-off pattern): `httpRoute` + `clientTls` on, `ingress.enabled: false`
  (no Ingress / Ingress CA Secret for that render).
- Soft note when both Ingress mTLS and Gateway client TLS would be on (NOTES warning only — no hard `fail`).
- **Non-goals:** remove Ingress templates; change chart defaults to force Ingress off globally; live elise/draven DNS or
  cert validation; commits in external Argo repos.

## Capabilities

### New Capabilities

_None._

### Modified Capabilities

- `helm-httproute`: Fairagro Ingress-off / Gateway-preferred docs and values pattern; Ingress templates retained for
  minikube-oriented smoke.

## Impact

- Chart: `NOTES.txt`, optional new/extended `charts/test_deploy/` overlay, comments in `values.yaml` as needed.
- Docs: `docs/helmchart_related.md`, `openspec/specs/helm-httproute/`.
- Issue: #741. Linked follow-ups may cover live cutover / external Argo sync.
