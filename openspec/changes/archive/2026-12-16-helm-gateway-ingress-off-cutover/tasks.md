# Tasks

## 1. Spec and operator docs

- [x] 1.1 Update `openspec/specs/helm-httproute/spec.md` per delta (Fairagro Gateway-preferred; Ingress retained;
      Ingress-off overlay scenario; docs requirements) — verify text matches
      `openspec/changes/helm-gateway-ingress-off-cutover/specs/helm-httproute/spec.md` after apply/archive sync intent
- [x] 1.2 Update `docs/helmchart_related.md` and chart `NOTES.txt`: Gateway owns Fairagro optional client TLS; Ingress
      mTLS legacy/local; remove “cutover tracked in #741” as open work; optional dual-mTLS NOTES warning — verify
      wording by reading rendered NOTES with HTTPRoute/`clientTls` on

## 2. Fairagro Ingress-off values pattern

- [x] 2.1 Add `charts/test_deploy/values-fairagro-gateway.yaml` (HTTPRoute + clientTls on, `ingress.enabled: false`,
      dummy auth like sibling overlays); document usage in file header and `docs/helmchart_related.md` — verify
      `helm template … -f charts/test_deploy/values-fairagro-gateway.yaml` emits HTTPRoute + SnippetsFilter and no
      Ingress / Ingress CA Secret
- [x] 2.2 Adjust `values.yaml` comments if they still say cutover is only #741 — verify comments match docs

## 3. Quality

- [x] 3.1 `openspec validate helm-gateway-ingress-off-cutover` — pass
- [x] 3.2 Helm template smoke for `values-httproute.yaml` and the new Fairagro overlay — pass

## Workflow follow-up

- After apply + commits/push: draft PR with `Fixes #741`.
- Live DNS/elise/draven and external Argo sync remain outside this PR (linked follow-up if needed).
- Archive after review.
