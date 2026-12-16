## MODIFIED Requirements

### Requirement: Dual-path with Ingress

Enabling HTTPRoute MUST NOT require disabling Ingress. Ingress and HTTPRoute SHALL remain independently feature-flagged.
The chart MUST retain the existing Ingress templates for local smoke and legacy installs. Fairagro-style public hostname
deploys SHOULD use HTTPRoute with optional Gateway client TLS and MUST NOT rely on Ingress nginx client mTLS as the
recommended path.

#### Scenario: Both paths enabled

- **GIVEN** Ingress and HTTPRoute are both enabled in values
- **WHEN** the chart is rendered
- **THEN** both an Ingress and an `HTTPRoute` manifest are produced

#### Scenario: Ingress-only remains valid

- **GIVEN** Ingress is enabled and HTTPRoute is disabled
- **WHEN** the chart is rendered
- **THEN** only Ingress exposure is produced (no `HTTPRoute`)

#### Scenario: Fairagro Ingress-off pattern renders Gateway only

- **GIVEN** values that enable HTTPRoute and Gateway client TLS and disable Ingress
- **WHEN** the chart is rendered
- **THEN** an `HTTPRoute` and client-TLS `SnippetsFilter` are produced and no Ingress (and no Ingress-owned client CA
  Secret) is produced

### Requirement: Document dual-path and deploy constraints

Operator-facing documentation (Helm chart NOTES and charts operator docs (`docs/helmchart_related.md`)) SHALL describe:

1. Independently feature-flagged Ingress and HTTPRoute; Ingress templates remain for local minikube smoke / legacy.
2. For Fairagro public hostnames, Gateway `HTTPRoute` with optional chart `SnippetsFilter` client TLS is the recommended
   path; Ingress nginx client mTLS is legacy and MUST NOT be recommended for those hostnames.
3. When Gateway client TLS is enabled, optional client certificate verification and upstream cert headers are provided
   by the chart `SnippetsFilter` (platform must mount the project CA and enable snippets on the Gateway dataplane).
4. That the Helm release namespace MUST be allowed by the target ListenerSet allowlist (currently
   `fairagro-advanced-middleware` on platform inventories).
5. A documented values overlay (or equivalent) that enables HTTPRoute + Gateway client TLS with Ingress disabled for
   Fairagro-style Ingress-off renders.

#### Scenario: NOTES mention dual-path when HTTPRoute is enabled

- **GIVEN** HTTPRoute is enabled
- **WHEN** Helm NOTES are rendered
- **THEN** the notes mention Gateway attachment and the ListenerSet namespace constraint

#### Scenario: NOTES mention Gateway client TLS when enabled

- **GIVEN** HTTPRoute and Gateway client TLS are enabled
- **WHEN** Helm NOTES are rendered
- **THEN** the notes also mention optional client TLS via the chart SnippetsFilter

#### Scenario: Docs mark Ingress mTLS legacy for Fairagro hostnames

- **GIVEN** operator docs for the chart exposure paths
- **WHEN** an operator reads the Ingress vs Gateway guidance
- **THEN** Gateway optional client TLS is described as the Fairagro path and Ingress nginx mTLS is described as legacy /
  local-smoke oriented
