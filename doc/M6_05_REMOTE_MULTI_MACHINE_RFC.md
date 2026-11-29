# M6-05 — Remote / Multi-Machine RFC (REVIEWED DRAFT)

| Field | Value |
|---|---|
| Status | **REVIEWED DRAFT — proposal only; decision: no change (see §12); requires second-party security review before any implementation.** A 2026-11-29 model-assisted adversarial review is recorded in §6A; it is not a second-party review and GAP-7 stays OPEN. |
| Roadmap item | M0 review §9.6 M6-05 远程/多机独立 RFC (依赖 M4-06、M5-06 退出验收与实际运行数据) |
| Drafted from | `main` @ `85845de` (2026-11-29) |
| Review log | 2026-11-29 review against §12.45–§12.57 (cites §12.45/§12.47/§12.48/§12.51–§12.57; was labelled "§12.53–§12.57") — original draft 2026-11-22 @ `fca82c8`; `85845de` authored 2026-11-28, reviewed at 2026-11-29; 2026-11-29 model-assisted adversarial review (§6A) — GAP-7 remains OPEN |
| Deliverable type | RFC per roadmap: "基于实际瓶颈评估 SSH/VPN、授权、TLS、Worker 身份、文件/DB 一致性；不直接实现" — threat model, protocol options, failure scenarios, migration, and an explicit "no change" option. |
| Hard non-goals of this document | No implementation, no network actions, no public listener (not even behind a flag), no changes to any existing module, no dependency additions. This document changes nothing except adding itself. |

> **M6 exit-gate rule this RFC obeys:** "任何远程或多机能力先有单独 RFC；未批准不开放公网监听"
> — any remote/multi-machine capability requires this RFC first, and until approved
> nothing may open a non-loopback listener.

---

## 1. Why this RFC exists now — and why it does NOT unblock itself

TeamCraft 2.0 is currently, by design, single-machine:

* `teamcraft/leader.py` (M1-07): "Deliberate scope limits (CEO M1-07 gate D):
  single machine, local SQLite only, NO background service, **no clock synchronized
  across hosts**."
* `teamcraft/storage.py` (M1-03): refuses network/sync mounts
  (`UnsupportedLocationError`), requires absolute non-symlink paths, and states that
  "WAL success is capability evidence, not proof of locality". The authoritative
  database is intentionally unable to live on shared storage.
* `teamcraft/api/config.py` (M3-01): binds `127.0.0.1` by default; a non-loopback
  bind needs an explicit `allow_non_loopback` opt-in because "localhost is not a
  trust boundary, external exposure needs deliberate opt-in" (PLAN §9.2-1).
* `teamcraft/herdr_adapter.py`: Herdr is a **local CLI subprocess contract**; worker
  sessions are local terminal-tab processes.
* `teamcraft/providers.py` (M5-01): oMLX is probed only over the loopback model
  directory; no provider endpoint beyond loopback is registered.
* `teamcraft/router.py` (M5-02): locality is the closed vocabulary `{local, cloud}`
  — there is **no concept of "remote worker host"** in any existing decision.

The roadmap conditions M6-05 on "实际运行数据" (real running data) and M4-06/M5-06
exit acceptance. **was (2026-11-22): Section 3 records that this evidence is
currently missing.** **now (2026-11-29, `85845de`):** some of it exists — the M5-06
single-host pilot (§3.3, §12.56), real Herdr delivery (§12.53/§12.54), and the
M5-01/M5-02/M6-04/M6-06/M6-07 upstream acceptances. What is still missing is the
*decision-relevant* part: no queue/utilization/concurrency telemetry (GAP-1) and no
proven benefit. The honest default conclusion (Section 9) is therefore unchanged:
**choose "no change" for now**, and use this RFC as the frozen design space so a
later decision is a review, not reresearch.

## 2. What problem remote execution is supposed to solve

Candidate motivations, ranked by how likely the repository evidence says they are:

1. **CPU/GPU capacity for local inference** — a second machine hosting oMLX or a
   lab machine with more VRAM. **was (2026-11-22): unmeasured** — "no utilization
   or queueing data exists in the repo (GAP-1)". **now (2026-11-29):** single-host
   inference cost is measured, but a *cross-host need* is still not. The M5-06 local
   pilot (§12.56, `10323d8`) ran 8 tasks × 2 arms on one host and recorded:
   single arm wall 422.754 s / generation 416.590 s; mixed arm wall 530.958 s /
   generation 471.780 s; 112.430 s of model loading in total (≈51.4 s of it model
   switching inside the mixed arm); 2/8 tasks truncated at `finish_reason=length`
   with an 8192 cap in **each** arm (`parse_csv_line`, `top_k_frequent`). There is
   still **no** queue-depth, utilization or concurrency telemetry (GAP-1 stays OPEN),
   so these numbers describe a measured **single-machine** constraint — they do
   **not** constitute evidence of a cross-host requirement.
2. **Parallel isolation** — run multiple risky write-tasks on separate physical
   hosts. Already largely served locally by M4-02 per-task git worktrees; marginal
   benefit unknown.
3. **Availability / seat-sharing** — CEO on one machine, workers on another.
   Convenience only; adds the largest identity surface (Section 5).
4. **Cost arbitrage (cloud/GPU spot)** — already served *without* multi-machine
   TeamCraft through the M5-03 approved cloud-escalation path (cloud *model* calls,
   not cloud *worker hosts*). Do not conflate "run a model remotely" (exists,
   budgeted, approved) with "run a worker host remotely" (this RFC).

**Decision-relevant fact (reviewed 2026-11-29):** was: "none of these motivations
is currently backed by a measured bottleneck" and "we have no bottleneck log."
now: exactly one input is measured — single-host inference latency/throughput and
model-load cost (§12.56) — and it reads as a **cost**, not a bottleneck attribution.
The pilot's mixed arm was *slower* than the single arm (+108.2 s wall) with the same
6/8 success, and no queue, utilization or concurrency telemetry exists (GAP-1 OPEN).
A measured local cost is therefore not a measured need to distribute work across
hosts; the roadmap's "基于实际瓶颈" condition remains unmet.

## 3. Evidence base and explicit gaps

### 3.1 Evidence that EXISTS in this repository (single-machine proven floor)

| Evidence | Source | What it proves |
|---|---|---|
| Single-writer SQLite authority with WAL + checkpoints + verified backup/restore | `teamcraft/storage.py`, `tests/test_storage_m103.py` | A durable local authoritative store with corruption fail-closure |
| Lease/epoch fencing, stale-leader commit rejection | `teamcraft/leader.py` | One authoritative host may serialize and fence writes — **explicitly single-machine** |
| Loopback-default API with explicit opt-in refusal for external binds | `teamcraft/api/config.py`, `serve.py` | The project already has a deliberate "exposure is a decision" gate |
| Worker = local Herdr tab; transport errors normalized; unknown results quarantined | `teamcraft/herdr_adapter.py`, `recovery.py` (M2-05), `wake.py` (M2-09) | Conservative UNKNOWN semantics exist for local session loss |
| Per-task worktrees, Diff Gate, evidenced delivery, CLEANABLE cleanup | `worktrees.py` (M4-02), `verification.py` (M4-03/04), `delivery.py` (M4-04/05), `recovery.py` (M4-06) | Artifact-level evidence chain **with files on the same host as the DB** |
| Capability snapshots probed locally, health staleness fail-closed | `providers.py` (M5-01), `router.py` (M5-02) | Identity-adjacent facts (harness/provider/model versions) are already recorded with source + probe time |
| Sanitized export with manifest digests, path/secret scrubbing | `diagnostics.py` (M6-03) | A proven pattern for **crossing a boundary with artifacts safely** |
| Immutable briefs bound by digest | `briefs.py` (M2-03) | Task intent can be shipped to another machine as verified inert text |

### 3.2 Evidence that was UNAVAILABLE at draft time (gaps + status as of 2026-11-29)

Quotes in the *Status quote / source* column reproduce the **draft-time (2026-11-22)**
wording; the last column records status as of 2026-11-29. Where a later measurement
partially supersedes a quote, it is named explicitly beside the quote rather than
edited into it.

| Gap | Status quote / source | Consequence for this RFC | Review status (2026-11-29) |
|---|---|---|---|
| **GAP-1 — real multi-machine bottleneck data** | **draft-time (2026-11-22) original:** "No utilization, queue-depth or wall-clock dataset exists in the repo" — the 2026-11-29 single-host wall/generation/load figures (§12.56) are additive, not a queue/utilization dataset | Option selection (§4) cannot be justified by "actual bottleneck"; only by architecture reasoning | **OPEN** — the M5-06 pilot adds single-host wall-clock/generation/load figures (§12.56) but still no queue, utilization or concurrency data |
| **GAP-2 — M5-06 real cloud-vs-mixed comparison** | M0 review 12.29: "当前条件不足，纯云端与混合模式的真实对照实验延期，未记录实际收益" — tool accepted (`470d5c3`, 90 tests), real experiment deferred; `experiment.py` labels synthetic runs `synthetic_rehearsal` which "can NEVER make a claim" | No quantified benefit statement about remote capacity may be made here | **RESOLVED (measurement ran)** — benefit unproven; formal cloud-vs-mixed comparison PENDING. Local pilot ran (§12.56, `10323d8`); both arms 6/8, mixed slower |
| GAP-3 — M5-01 independent acceptance | 12.25: "待独立 tester 验收" | Provider/harness fact layer is not independently confirmed; remote identity schemes sit on top of it | **RESOLVED** — independent acceptance PASS after D1–D7 fixes (§12.51, `eab13f4`); router later wired into dispatch (§12.57, `85845de`) |
| GAP-4 — M5-03 deferred validations | 12.27: "两项验证延期" | Budget/escalation semantics unverified in real cloud spend | **PARTIAL** — upstream acceptance is RESOLVED (escalation chain §12.53, real Herdr delivery §12.54), but real cloud forward dispatch is still PENDING (§12.52, re-affirmed §12.56) |
| GAP-5 — Claude / M6-06 cross-harness E2E | §9.6 M6-06 still open; local Claude not installed | Worker-harness matrix is incomplete before even considering remote hosts | **RESOLVED** — M6-06 closed path B (§12.45); M6-07 Claude real local leg PASS (§12.47) and M6-07 closed (§12.48). Both are single-machine |
| GAP-6 — no operational hours with M4-06 cleanup + real parallel load | M4-06 exit gate text exists; long-run data absent | Failure-mode probabilities for remote are guesses, flagged as such | **OPEN** — no long-run operational dataset was added across the reviewed sections (§12.45–§12.57 scope) |
| GAP-7 — no threat-model review by a second party | none exists | This RFC's threat model (§6) is first-pass only and requires review | **OPEN** — still no second-party security review of §6. The 2026-11-29 model-assisted adversarial pass (§6A) adds 17 findings but is explicitly *not* a second-party review and does not change this status |

**Rule adopted:** every decision in §10 names the gaps it is blocked on. No gap may
be closed by assumption; each needs the listed artifact.

### 3.3 Evidence added since the draft (2026-11-28/29)

The draft above was frozen at `fca82c8` (2026-11-22). The following repository facts
were added afterwards and are the basis for the recomputed §9/§10. Each is cited by
review section and commit so it can be checked in `doc/TEAMCRAFT_2_0_M0_REVIEW.md`.
The reviewed range is **§12.45–§12.57**; the evidence below is actually drawn from
§12.45/§12.47/§12.48/§12.51–§12.57 (was labelled "§12.53–§12.57").

1. **M5-06 local pilot — §12.56, commit `10323d8` (2026-11-28).** 8 tasks × 2 arms,
   loopback-only oMLX, N=1, temperature=0, max_tokens=8192. Both arms scored 6/8.
   single: wall 422.754 s / generation 416.590 s, reasoning 21584, 2 truncations.
   mixed: wall 530.958 s / generation 471.780 s, reasoning 24479, same 2 truncations.
   Model loading 112.430 s in total, ≈51.4 s of switching in the mixed arm. Router
   chose 6 normal → 4bit and 2 high-risk → oQ4e with 0 refusals. **Conclusion:** the
   single-host inference cost is now measured, but (a) there is no queue/utilization
   telemetry, (b) mixed was slower, and (c) there is no cloud arm, so **no cross-host
   benefit is demonstrated**. N=1, single host, same-family quantized models; the
   verifier is a correctness guard, not a security boundary.
2. **Real Herdr Wake — §12.53 (`ff5393e`) and §12.54 (`08e4308`).** §12.53 proved
   real prompt delivery at session-store level (prompt sha256 matched) while the
   runner conservatively stayed `unknown`. §12.54 reached runner-level
   `submitted`/`delivered` with `ceo_acknowledged=false`; the 289-byte core prompt
   matched the session store (plus one transport-appended trailing space), and replay
   with a stale session id was rejected at the gate with zero side effects. **CEO ack
   still did not occur.** This strengthens the local wake contract; it says nothing
   about remote hosts.
3. **M6-06 / M6-07 — §12.45, §12.47, §12.48.** OpenCode and Codex real local-only
   legs (§12.45; the local task-branch commits recorded there are not on `main`), and
   Claude real local leg on local oMLX (§12.47, same caveat), with M6-07 closed
   (§12.48). All three are **single-machine**; the cross-harness matrix gap is closed
   without any remote execution.
4. **Router wired into dispatch — §12.57, commit `85845de`.** Local-only catalog
   candidates, provider-name matching, Attempt capability binding, immutable route
   decisions, and fail-closed startup. The router vocabulary is still
   `{local, cloud}` for **model calls**, and there is still **no "remote worker host"
   concept**; no cloud candidate is configured on this host.
5. **Upstream acceptances already landed — §12.51 (`eab13f4`) and §12.55
   (`d19c10a`).** M5-01/M5-02 independent acceptance PASS (D1–D7 fixed), and M6-04
   template data layer wired into runtime brief creation with independent acceptance.
   These close the *upstream* conditions the draft listed; they do not add a remote
   requirement.

**Net effect:** the measurement gap for M5-06 is closed, most upstream acceptance
gaps are closed, and the remaining blockers are narrower but harder: GAP-1 (no
bottleneck telemetry), GAP-4's real cloud-spend leg, GAP-6 (no long-run ops data),
and GAP-7 (no second-party threat review). None of the new evidence shows a need to
run work on a second host, so the verdict is recomputed — and unchanged — in §9.

## 4. Architecture-level option comparison

Common invariant across ALL options (non-negotiable, drawn from §3.1):

> **One host — the CEO host — owns `teamcraft.db`, the Leader lease, approvals,
> the router decisions, and the verification/acceptance verdicts. Remote hosts
> execute and produce artifacts; they never commit authoritative facts.**

### Option A — Single machine, no change (baseline / "不做" option)

**was (2026-11-22):** "Everything stays as at `fca82c8`." **now (2026-11-29):** the
reviewed baseline is `85845de`; Option A still means no new authority, identity or
listener surface — it does not mean the codebase is frozen.

* **Authority:** trivially single-writer; lease/fencing semantics unchanged.
* **Identity surface:** unchanged — none added.
* **Failure modes:** already covered by M2/M4 machinery.
* **Cost:** capped by one host's capacity; cloud *models* remain available via
  M5-03 budgeted escalation without touching this design.
* **Reversibility:** N/A (nothing to undo).

### Option B — SSH-launched remote workers (brokering from the CEO host)

CEO host holds an SSH key per enrolled worker host and launches a thin
"remote worker agent" (in this design, a scripted sequence invoking the same
local worker CLI/Harness commands) over an outbound SSH connection on the
private network. Brief delivery is push (scp/stdin of the digest-bound
`brief.content`); artifacts return as git refs (feature branches only, never
protected bases) plus bounded log/patch bundles validated with
manifest-digest verification patterned on M6-03.

* **Transport:** SSH (port 22, or port-forwarded over a VPN), TLS-equivalent KEX;
  no listening TeamCraft service on the remote side beyond `sshd` itself.
* **Authority:** unchanged — remote agents return *proposals* (branch + report);
  Diff Gate, verifier runs and DONE transitions stay on the CEO host.
* **Identity:** SSH key pair per host + a registered fingerprint in a future
  `worker_hosts` table (append-only); key revocation = delete/fence registration.
* **Consistency:** git is the only shared mutable medium; it is offline-tolerant
  and converges by fetch; no shared filesystem, no DB over network (banned by
  `storage.py` policy).
* **Failure modes:** SSH drop mid-task → the attempt stays UNKNOWN and follows the
  M2-05 conservative path (never auto re-dispatch); stale-agent writes surface as
  unexpected branch content and die at the local Diff Gate.
* **Added surfaces:** SSH private keys on the CEO host (must live outside the DB —
  consistent with M5-01 "不读取/存储明文密钥"); `sshd` on worker hosts.
* **Complexity:** low-to-medium; operationally the most boring option.

### Option C — Private-network service plane (VPN mesh + remote worker daemons)

Worker hosts run long-lived daemons that dial out over a private overlay
(e.g. Tailscale-class VPN or site-to-site WireGuard; **never plain public
Internet**) to a CEO-host listener, receive work items, stream progress, and push
artifacts over mTLS or short-lived bearer tokens.

* **Transport:** overlay network + authenticated HTTPS/WebSocket; requires
  enabling the currently refused non-loopback bind (`allow_non_loopback`) with a
  real TLS story, token issuance, rotation and revocation.
* **Authority:** same invariant as B, but enforcement shifts from "the remote has
  no DB and no SSH" to "the API authenticates and authorizes every call" — a
  strictly larger correctness-and-security burden (every endpoint must stay
  authz-correct forever).
* **Identity:** machine enrolment ceremony, per-daemon identity, short-lived
  tokens; mapping daemon identity ↔ recorded Attempt/harness snapshot
  (M5-01-style facts with source + probe time).
* **Consistency:** same artifact-only rule; streaming adds ordering/replay
  concerns; must reuse M2-04/M2-09 seq/dedupe discipline on any event stream.
* **Failure modes:** partition storms, token replay, clock skew (cross-host epoch
  is explicitly *not* available — see `leader.py`), daemon-version drift between
  two harness installs.
* **Complexity:** high; largest credential surface; strongest anti-requirements in
  the roadmap ("多机一致性和凭证面显著扩大").

### Comparison summary

| Dimension | A: no change | B: SSH broker | C: service plane |
|---|---|---|---|
| Authoritative DB location | local | local (invariant) | local (invariant) |
| New credential surface | none | SSH keys on CEO host | TLS + token PKI + enrolment |
| New listeners | none | `sshd` on workers (pre-existing) | TeamCraft listener off-loopback |
| Cross-host clock dependency | none | none required | token/lease lifetimes need drift handling |
| Consistency mechanism | n/a | git + digest-verified bundles | git + streaming dedupe/replay |
| Failure conservatism | existing M2/M4 | maps onto M2-05 UNKNOWN | new partition semantics to prove |
| Rollback simplicity | n/a | revoke key, stop launching | revoke plane-wide, drain sessions |
| Ops burden | none | low–medium | high |
| Evidence to choose (gaps) | — | GAP-1, GAP-7 | GAP-1, GAP-2, GAP-7 + TLS/token review |

**Architecture preference if ever approved: B before C.** C is only considered if
B demonstrably pays its way and operational data (GAP-1) shows a real need for
push/streaming semantics.

*Recomputed 2026-11-29:* the "evidence to choose" row above is stale in one respect —
GAP-2's measurement gap and GAP-3/GAP-5 are closed (§3.3). The gating gaps for both
options remain **GAP-1** and **GAP-7**, plus the TLS/token review for C. Closing an
upstream gap does not make a remote option cheaper or more necessary; see §9.

## 5. Worker identity and trust boundaries

* **Trust root stays singular.** The CEO host's SQLite + lease is the only place
  a fact becomes true. A remote host is an **untrusted execution cell**: it may
  read only the specific immutable brief content it was dispatched (digest-bound
  via M2-03), the repo checkout pinned to the task's worktree commit, and its own
  toolchain.
* **Enrolment (future, not built here):** one row per worker host recording
  {host id, public key fingerprint or cert identity, harness/provider capability
  snapshot from M5-01-style probes, registered-by actor, status ∈
  {enrolled, fenced, retired}}. Append-only; fencing never deletes history.
* **Attempt binding:** each remote Attempt stores the worker-host identity
  alongside the existing session/harness facts, so every remote action remains
  traceable — the same "可追溯到来源" principle as M5-04 usage rows.
* **What remote identity NEVER grants:**
  * write access to `teamcraft.db` or any authoritative table;
  * approval authority — Approvals stay human-local (M1-05/M4-05 pattern:
    merge Commands always bound to a human Approval executed by the fenced Leader);
  * router policy — remote hosts consume routing decisions, never set them
    (`local`/`cloud` locality stays a property of the *model call*, while remote
    workers would be a separate, orthogonal host concept — see D3);
  * ownership takeover — Leader lease semantics do not extend across hosts; a
    remote agent cannot "become leader" under any network condition.
* **Secrets:** private keys/tokens live in the OS credential store or a
  key file outside the runtime directory, never in the DB, never in diagnostics
  bundles (M6-03 scrubbing must be re-verified to cover new token shapes —
  test obligation, GAP-adjacent).
* **Revocation:** fencing a host must stop all future dispatch instantly and
  mark its in-flight attempts UNKNOWN→quarantine (no credit for self-reported
  completion until reconciled against repo/PR facts, exactly the M2-06/M4-04
  discipline).

## 6. Threat model (first-pass — requires second-party review, GAP-7)

> §6A below records a 2026-11-29 **model-assisted** adversarial pass over §4–§8. It is
> not a second-party review, does not close GAP-7, and does not replace this table.

| # | Threat | Surface | Mitigation (design-level) | Status |
|---|---|---|---|---|
| T1 | Compromised worker host fabricates "done" | report channel | Done is never self-reported: verifier commands re-run on CEO host against returned commit; Diff Gate unchanged | pattern exists (M2-06/M4-03) |
| T2 | Stale worker acts after fencing | dispatch channel | Local epoch fencing can't reach remote; mitigation = fencing + immediate drain + UNKNOWN quarantine; success commits from fenced hosts rejected locally by identity check at ingest | needs new ingest-time host-id check (future work) |
| T3 | SSH key / token theft | credential store | OS keystore, short-lived tokens (C only), revoke-and-fence runbook; DB never stores plaintext (M5-01 principle) | review needed |
| T4 | Artifact exfiltration (source/logs) | return channel | Bundles pass M6-03-style sanitization + manifest digests; size bounds; retention policy for returned logs | pattern exists |
| T5 | MITM / endpoint impersonation | transport | SSH KEX (B) or TLS + pinned identities over private overlay (C); never plain TCP, never public listener (roadmap gate) | design only |
| T6 | Replay of old briefs/results | dispatch/return | Briefs are immutable + digest-bound; results carry Attempt id + expected task version; CAS on task version at ingest | pattern exists |
| T7 | Toolchain drift on remote host changes verification meaning | environment | Capability snapshots with probe timestamps at dispatch (M5-01); verification executes inside the same enrolled image or re-runs locally | needs evidence, D4 |
| T8 | Scope creep (mesh ambitions) | governance | This RFC splits B/C; C additionally gated on B's operational data | governance |
| T9 | DNS/routing spoofing (C) | overlay | Overlay-native identity (cert/key), not DNS trust | design only |

T1–T9 above are the drafting model's first pass and are **not replaced** by §6A;
§6A extends them without deleting any row.

### 6A Independent model-assisted adversarial review (2026-11-29)

**Reviewer and standing.** Reviewer = `deepseek-flash` (DeepSeek; a **different vendor**
from the model that drafted and revised this RFC), run through **OpenCode** in a
separate session with only this document as input. This is a **model-assisted adversarial
review — NOT a human second-party security review**. It is recorded to reduce first-pass
blind spots, not to discharge any gate: **`GAP-7 remains OPEN`**, and reopening item 2
(§12) is still unmet.

**Method.** Chapter-by-chapter red team of §4 (options), §5 (identity and trust
boundaries), §6 (threat model), §7 (data authority) and §8 (failure, recovery,
migration), with §9–§10 read only to check that the conditions and triggers actually
cover what the earlier chapters claim. Per chapter: enumerate attacker capabilities and
preconditions, locate the claimed mitigation, then test whether the text names an
**enforcement point** or only an intention. *Sufficient* = an enforcement point is named;
*Partial* = the mechanism is named but not the point where it is applied; *Missing* = the
text is silent.

**Limits.** Document-only: no code inspection, no running system, no network action, no
exploitation attempt, no access to artifacts beyond this file. Severities are
**conditional on Option B or C being built as written**; under the chosen Option A they
are latent. Findings deliberately overlap: one root cause (the RFC states remote trust
constraints as policy while the remote side is, by definition, the party that must obey
them) produces several distinct failure modes.

**Findings (17).**

| ID | Category | Attacker capability & precondition | RFC sections | Existing mitigation | Recommended disposition | Severity |
|---|---|---|---|---|---|---|
| F01 | Identity / credential | Same-user malware, a backup, a diagnostics bundle or a stolen laptop gives read access to the CEO host's private key file or live `ssh-agent` socket. No worker-host compromise needed. | §4 Option B, §5 Secrets/Revocation, §6 T3, §10 D2 | **Partial** — keys are kept out of the DB and out of bundles (M5-01 principle), but there is no per-host key isolation, no forced-command restriction and no ban on agent forwarding. | **Text revision** (adopted): §11 bans agent forwarding, shared broker keys and any dispatch key that can write protected bases or tags; D2 requires a per-host forced-command key. Refuse B until D2 evidence exists. | High |
| F02 | Authorization / ref scope | A compromised worker host holding repo push credentials pushes to a base branch, a tag or an unrelated branch. | §4 B, §7 rule 2, §11 | **Partial** — "push only the task's own branch" is stated as policy; nothing on the remote makes it true, and a key that can push one branch usually can push others. | **Gate** (adopted): branch-scoped deploy key plus server-side protected refs recorded as D2 evidence. §11 forbids dispatch credentials that can write protected bases or tags. | High |
| F03 | Evidence forgery / verification integrity | The worker host controls the returned commit, including the tests, fixtures, harness config and lockfiles the CEO-side verifier reads. | §5, §6 T1, §7 rule 3, §8 | **Partial** — T1 re-runs verification locally, but a commit that edits verification inputs makes the local re-run execute attacker-chosen checks. §3.3 itself warns the verifier is a correctness guard, not a security boundary. | **Text revision** (adopted): §11 requires verification inputs (tests, verifier code, config, lockfiles) to come from the pinned CEO base, never the returned branch; any diff touching them is high-risk and needs human review. D4 evidence extended. | High |
| F04 | Evidence forgery / telemetry | The worker host fabricates logs, wall-clock numbers and usage rows that look plausible. | §6 T1, §7 rule 3 | **Partial** — "done" is not self-reported, but logs and usage are, and the RFC never separates untrusted annotation from evidence. | **Text revision** (adopted): remote logs and usage numbers are untrusted annotations; only locally re-executed verdicts and fetched repo refs count as evidence. | Medium |
| F05 | Data consistency / git ingest | A malicious or compromised remote pushes a commit carrying `.gitmodules` with an attacker URL, raw gitlinks, hooks, or oversized objects/refs. | §4 B, §7 rules 1–2, §8 | **Missing** — "git is the only shared mutable medium" is treated as inherently safe; nothing forbids recursive submodule fetch, hook execution or object-size abuse on ingest. | **Text revision** (adopted): §11 forbids recursive submodule fetch, hook execution and unbounded object/ref size on ingested refs; recorded as a D8 drill. | High |
| F06 | Clock / ordering | The remote host reports a manipulated completion time, or an operator replays an old completion envelope. | §4 B failure modes, §6 T2, §8 clock row, §10 D5 | **Partial** — B correctly needs no cross-host epoch for the *lease*, but attempt ordering and ingest timestamps still read wall clock and the RFC does not say so. | **Text revision** (adopted): ingest ordering uses a CEO-local monotonic sequence; remote timestamps are annotations only. D5 unchanged — still no cross-host TTL. | Medium |
| F07 | Availability / DoS | A reachable-but-hostile `sshd`, or simply a hung host, plus N hosts x unbounded dispatch, pins the single broker process. | §4 B, §8 | **Missing** — UNKNOWN covers correctness after a drop, but there is no dispatch concurrency cap, connect/command timeout or circuit breaker; one process on one host is the whole broker. | **Gate** (adopted): bounded per-host concurrency, SSH timeouts and a breaker registered as a D8 pilot requirement. No code now. | Medium |
| F08 | Authorization / approval confused deputy | The worker host supplies the prose, logs or diff summary a human reads at approval time, or induces an approval prompt with attacker-chosen framing. | §5 approvals bullet, §6, §9 condition 5, §12 | **Partial** — approvals stay human-local and bound to the fenced Leader, but the provenance of the *content being approved* is unspecified. | **Text revision** (adopted): §11 — approval surfaces show only locally computed commit/diff digests; remote-supplied prose can never be approval content. | High |
| F09 | Replay / Wake | Anyone replaying a captured dispatch envelope or stale session id, or whose old brief is re-accepted at ingest. | §4 B and C, §6 T6, §8, §3.3 item 2 | **Partial** — §12.54 proved local Wake replay rejection, but the RFC applies seq/dedupe discipline explicitly only to Option C and never says a *remote dispatch* carries a locally minted nonce. | **Text revision** (adopted): §11 forbids remotely triggered Wake; every dispatch carries attempt id + task version + brief digest + leader epoch and ingest is idempotent on that tuple (D8). | High |
| F10 | Routing / enforcement | An operator, a config preference or a convenience override routes a task the router would refuse onto a remote host. | §4, §5 router bullet, §10 D3 | **Missing** — router locality is `{local, cloud}` and has no host dimension, so there is literally no enforcement point at which "this task may not leave the CEO host" can be expressed. | **Text revision** (adopted): §11 — no host preference may override a router decision, and no high-risk-tagged task is dispatched remotely until D3 host-locality enforcement is reviewed. Router vocabulary stays unchanged. | High |
| F11 | Audit / diagnostic leakage | Anyone who obtains a diagnostics bundle or a returned log; or a remote host echoing its environment and paths back into the bundle. | §5 Secrets, §6 T4, §7 rule 3 | **Partial** — M6-03 scrubbing exists, but §5 already admits it must be re-verified for new token shapes, and hostnames, tailnet names, key filenames and remote paths are not token-shaped. | **Gate** (adopted): scrubber test obligation extended to host identifiers and remote path shapes (D8); never include remote environment dumps in bundles. | Medium |
| F12 | Supply chain | Whoever controls what is installed on the enrolled worker host, or the bootstrap transport used to install it. | §4 B scripted sequence, §6 T7, §10 D4 | **Missing** — "same local worker CLI" presumes an install; there is no image pinning, lockfile verification, signature or bootstrap-authenticity requirement, and T7's capability snapshot records versions only after the fact. | **Text revision** (adopted): §11 forbids pipe-to-shell bootstrap and unpinned installs; D4 evidence extended to pinned image digest + hash-locked dependencies + authenticated bootstrap. | High |
| F13 | Identity spoofing (C only) | Holder of a cloned VM image or a leaked enrolment token joins the overlay as a new daemon. | §4 C, §6 T5/T9, §10 D7 | **Missing (design only)** — the enrolment ceremony and per-daemon identity are named, but nothing binds them to hardware or to a single-use ceremony. | **Gate** (adopted): D7 evidence extended to single-use enrolment and a cloned-identity test. Option C stays refused. | Medium |
| F14 | Governance / scope creep | Internal pressure rather than an external actor: "we built B, so C is next". | §4 C, §6 T8, §10 D6/D7 | **Partial** — B-before-C is stated, but D6/D7 carry no numeric cost ceiling for the plane. | **No text change** beyond the existing rejection; C remains refused. | Low |
| F15 | Confidentiality of briefs | An enrolled host reads everything it is sent; the boundary carries whole brief content. | §5 trust root, §7 rule 3 | **Partial** — briefs are digest-bound (integrity) but never stated to be confidential or secret-free. | **Text revision** (adopted): a brief digest proves integrity, not confidentiality; briefs must stay secret-free (noted in §7 rule 3). | Medium |
| F16 | Revocation race | A host that keeps running after being fenced still completes and pushes; the fence is not a kill switch. | §5 Revocation, §6 T2, §8 | **Partial** — T2 calls the ingest-time host-id check "future work", i.e. the fence guarantee is aspirational exactly when it matters. | **Gate** (adopted): fence-to-ingest rejection must be a shipped, tested precondition of any dispatch (D8), not future work. | High |
| F17 | Denial of wallet | A host that returns near-miss results repeatedly, forcing local re-verification and human triage. | §4, §10 D1 budget | **Missing** — no per-host attempt or cost accounting at ingest; UNKNOWN-only retry bounds cost per attempt, not per host. | **Gate** (adopted): per-host attempt/cost ledger in D8. | Low |

**Severity distribution:** 9 High, 6 Medium, 2 Low. The High findings cluster on four
root causes: (i) the CEO-side credential is the only real control and it is described as
custody policy rather than as a restricted, per-host, forced-command credential
(F01/F02); (ii) "the remote returns a proposal" presumes the proposal cannot edit the
rules by which it is judged (F03/F05); (iii) the authority boundary has no host dimension
in routing and no enforcement at ingest time (F10/F16); and (iv) the human approval step
is the last control but its input provenance is unspecified (F08), while its sequencing
assumptions are only proven locally (F09).

**Disposition — text revisions adopted in this pass:**

1. **§11** gains seven explicit "do not do" items from F01/F02/F03/F05/F08/F09/F10/F12
   (per-host forced-command keys and no agent forwarding; no verification input from the
   returned branch; no recursive submodule fetch or hook execution; no host-preference
   override and no remote high-risk dispatch before D3; no remote prose as approval
   content; no remote-triggered Wake; no unpinned install or pipe-to-shell bootstrap).
2. **§10 D2** now requires the key to be per-host, forced-command and unable to write
   protected bases or tags, with agent forwarding disabled (F01/F02).
3. **§10 D4** now requires the installed toolchain to be proven from a pinned image
   digest with hash-locked dependencies and an authenticated bootstrap (F12), in addition
   to the pinned-image re-verification sample.
4. **§10** gains **D8**, a single ingest-integrity gate collecting the drills that do not
   fit D2/D4: replayed dispatch rejected, post-fence ingest rejected, verification-input
   pinning demonstrated, scrubber coverage over host identifiers, per-host cost ledger
   (F05/F07/F09/F11/F16/F17).
5. **§7 rules 3–4** note that a brief digest proves integrity, not confidentiality
   (F15), and that ingest ordering is CEO-local monotonic so remote timestamps never
   order events (F06).
6. **§12** records this review, states that it does **not** satisfy reopening item 2, and
   keeps the verdict unchanged.

**Disposition — registered as gates, not narrative:** F07, F11 and F17 become D8 drills
rather than new prose (a drill either runs or it does not); F13 is written into D7;
F14 gets no new text at all — adding a cost ceiling for an option already refused would
imply it is closer to approval than it is. Every other finding above has an adopted text
change in the list.

**Effect on the verdict.** No finding makes Option A worse, and several make B/C more
expensive than §4's "low-to-medium complexity" and "largest credential surface"
claims imply: F01–F03 and F16 in particular describe controls that must be built and
tested *before* a first dispatch, not runbook sentences. That strengthens, and does not
change, the recommendation. **GAP-7 remains OPEN** — a model is not a second-party
human reviewer, and nothing here may be cited as "second-party security review
completed". The review also does not change **No change / No public listener**.

## 7. Data & DB authority rules (all options)

1. `teamcraft.db` stays on the CEO host's verified local disk (`storage.py`
   boundary unchanged; **banned: SQLite over NFS/SMB/synced folders, WAL over
   network, shared-write DB, DB replication to worker hosts**).
2. Git is the only shared mutable state, and only via explicit refs: task
   feature branches per M4-02 worktree naming; remote hosts may fetch the pinned
   base commit and push *only* the task's own branch; protected bases stay out
   of reach (M4-05 "不 push 受保护主分支" rule extends verbatim).
3. What may cross the boundary: digest-bound brief content, repo objects,
   bounded/sanitized logs and artifacts, capability snapshots, usage numbers
   (NULL-safe per M5-04). What never crosses: the DB, approvals, lease state,
   router policy, secrets. A brief digest proves **integrity, not
   confidentiality** (§6A F15): brief content must stay secret-free, and remote
   logs/usage are untrusted annotations, not evidence (§6A F04).
4. Ingest of returned artifacts is an *event producer* on the CEO host only:
   remote bytes become events/verifications after local validation, with the same
   idempotency keys so network retry cannot double-record (M1-05/M2-04
   discipline). Ingest ordering uses a **CEO-local monotonic sequence**; remote
   timestamps are annotations and never order events (§6A F06).

## 8. Failure, recovery, migration, rollback

**Failure scenarios and conservative mapping (no new trust invented for any):**

| Scenario | Behaviour |
|---|---|
| SSH/overlay drop mid-dispatch | dispatch result UNKNOWN → reconcile against repo refs; no auto re-dispatch (M2-05/M2-09 semantics) |
| Worker host dies mid-task | attempt UNKNOWN → escalated review; worktree/branch retained (M4-06: dirty evidence never auto-cleaned) |
| Branch pushed but bundle lost | task stays non-DONE; re-fetch allowed (git idempotent), digest mismatch → refusal + NEEDS_HUMAN |
| Host fenced mid-flight | self-reported completion quarantined; verifier verdicts only ever computed from commits already local |
| Clock skew | irrelevant in B by construction; in C tokens must use monotonic/relative lifetimes or overlay-native clocks — open item D5 |

**Migration (only if B approved later, staged):**
M0 enrol 1 non-privileged read-mostly host (docs/test tasks only, no auth/keys/
deploy tags — reusing M5-02 high-risk tag vocabulary as a *disallow* list);
M1 canary task set with all artifacts returned and locally verified; M2 measure
against GAP-1 metrics (success rate, wall-clock, human interventions, recovery
events, added ops cost) for a fixed period; M3 only then consider widening scope.
Each stage has an explicit stop rule: any fabricated-completion incident, any
credential loss, or any DB-integrity anomaly ⇒ halt and revoke, back to Option A.

**Rollback:** Option B→A = revoke keys, fence host rows, stop dispatch; nothing in
the DB depends on remote capability, so there is no schema downgrade; history of
remote attempts remains as append-only evidence. Option C additionally drains
tokens and disables the off-loopback bind — this is why C is gated strictly behind
B's demonstrated need.

## 9. Conditions for choosing "no change" (recommended today)

**was (2026-11-22, `fca82c8`):** select Option A (no change) while ANY of the
following holds — which, as of `fca82c8`, is ALL of them:

1. GAP-1: no measured single-machine bottleneck (utilization/queue data absent).
2. GAP-2: M5-06 real comparison deferred; "未记录实际收益" — no proven benefit.
3. GAP-3/4/5: upstream independent acceptances (M5-01, M5-03 validations, M6-06
   cross-harness) still open — remote identity and routing sit on those layers.
4. GAP-7: this threat model has had no second-party security review.
5. No approved credential story (SSH key custody or token PKI) exists or is
   reviewed.
6. The existing conservative machinery (worktrees, cloud-model escalation,
   budgeting) already covers the two real near-term needs: parallel write
   isolation and model capacity.

**now (2026-11-29, `85845de`) — recomputed against §12.45–§12.57 (cites §12.45/§12.47/§12.48/§12.51–§12.57):**

| # | Condition (was) | Recomputed | Basis |
|---|---|---|---|
| 1 | GAP-1 no bottleneck telemetry | **still holds (OPEN)** | §12.56 measures single-host wall/generation/load but records no queue depth, utilization or concurrency |
| 2 | GAP-2 no proven benefit | **still holds (re-based)** | the pilot ran (§12.56): both arms 6/8, mixed slower (+108.2 s wall, 24479 vs 21584 reasoning tokens); no cloud arm; benefit still unproven |
| 3 | GAP-3/4/5 upstream acceptances open | **no longer holds as written** | GAP-3 and GAP-5 RESOLVED (§12.51, §12.45/§12.47/§12.48); GAP-4 PARTIAL — escalation closed (§12.53/§12.54), real cloud dispatch still PENDING |
| 4 | GAP-7 no second-party threat review | **still holds (OPEN)** | no such review exists in the repo |
| 5 | No approved credential story | **still holds** | no custody/rotation design, review or revocation drill is recorded |
| 6 | Existing machinery covers near-term needs | **still holds** | worktrees + budgeted cloud-model escalation are unchanged; the pilot adds a measured local cost, not a new capability need |

So exactly **one** of the six conditions materially changed, and it changed in the
direction of "the upstream layers are now independently accepted" — **not** in the
direction of "remote execution is now justified". The four reasons for the verdict
are unchanged and, if anything, sharper:

1. **No GAP-1 evidence.** There is a measured single-host cost (§12.56) but no
   queue, utilization or concurrency dataset, so no bottleneck can be attributed to
   host capacity. A slow local run is not a demand for a second host.
2. **No credential design.** Options B and C both require a custody/rotation story
   that has not been designed or reviewed (D2).
3. **GAP-7 unresolved.** The §6 threat model is still first-pass; no second party
   has reviewed it.
4. **Benefit unproven.** The only controlled local comparison tied (6/8 vs 6/8) and
   the mixed arm was slower; the formal cloud-vs-mixed experiment remains PENDING
   (§12.29, §12.56).

"No change" is itself a roadmap-sanctioned outcome ("RFC … 和'不做'选项"), and it
is the honest recommendation until evidence, not enthusiasm, moves the numbers.

**Why not "provisional B"?** A provisional SSH-broker would still add a credential
surface, a remote identity row and new failure modes before GAP-1 or GAP-7 are
answered. That trades a measured local cost for an unmeasured remote risk — the
opposite of the conservative default this project uses everywhere else.

## 10. Decisions requiring later evidence (each names its gate)

| ID | Decision | Required evidence before it can be taken | Measurable trigger (added 2026-11-29) |
|---|---|---|---|
| D1 | Approve remote at all (A vs B) | GAP-1 measured bottleneck + GAP-2 class experiment on remote capacity + second-party review (GAP-7) | A dated operational artifact showing **sustained** single-host contention — e.g. p95 dispatch→first-token wait ≥ 120 s over ≥ 20 attempts across ≥ 7 consecutive days, **or** measured CPU/GPU utilization ≥ 90% for ≥ 30% of a 14-day window — **and** a written comparison showing the remote arm ≥ the single-host baseline. Alternative admissible **funding** enabler (not a gate waiver): a written, approved cloud-worker budget (named owner, cap, expiry) may fund a bounded comparison, but it does **not** substitute for the GAP-7 second-party threat review or for any item on the four-item reopening checklist (§12) |
| D2 | SSH key custody & rotation model | credential-store design review; revocation drill recorded (GAP-7); the key is per-host, forced-command, cannot write protected bases or tags, and agent forwarding is disabled (§6A F01/F02) | A second-party-reviewed custody design accepted **and** one recorded revocation drill: fence → in-flight attempts go UNKNOWN/quarantine, zero orphaned credentials, history append-only |
| D3 | Add `remote` host-locality to the router model, or keep locality = model-call-only and host-routing separate | router change requires M5-02 independent acceptance (GAP-3) first; must prove routing enforcement can't be weakened by host preferences | *was: blocked on M5-02 acceptance.* **now:** that acceptance is met (§12.51, §12.57); trigger becomes a written host-routing design review showing route enforcement cannot be weakened by host preference, plus an explicit decision that `locality` stays model-call-only |
| D4 | May verification ever execute ON the remote host and still count for M4 gates | reproducible-environment evidence: pinned image + capability snapshot + re-verification sample comparison (new evidence class; default NO); the installed toolchain must also be proven from a pinned image digest with hash-locked dependencies and an authenticated bootstrap (§6A F12) | A pinned-image trial whose sample (≥ 20 tasks) is re-verified locally with **100%** verdict agreement and **0** unexplained drift; any single disagreement keeps the default NO |
| D5 | Clock-sensitive leases/tokens across hosts | measured cross-host drift data; default remains "no cross-host epoch" per `leader.py` | A dated cross-host drift measurement over a stated window; any lease/token TTL margin must exceed measured drift by a reviewed factor. Absent that measurement, no cross-host epoch |
| D6 | Progress streaming (C-lite) worth the auth burden | B ran ≥ the canary period with ops metrics favorable; GAP-1 shows streaming necessity | B canary of ≥ 30 days or ≥ 20 tasks with success ≥ single-host baseline and human interventions ≤ baseline, **and** GAP-1 telemetry showing streaming (not polling) is the limiting factor |
| D7 | Approve Option C at all | D1–D6 green + TLS/token PKI review + firewall/overlay configuration audit + single-use enrolment with a cloned-identity test (§6A F13); public listener remains forbidden regardless (roadmap gate) | All D1–D6 triggers met **and** an independent TLS/token PKI review plus a firewall/overlay audit recorded as accepted, **and** a cloned node/image is refused enrolment. Public listener stays forbidden even then |
| D8 | Remote **ingest** integrity (added 2026-11-29, §6A): replay/nonce, fence-at-ingest, verification-input pinning, scrubber coverage, per-host cost bounds | one recorded drill per item: a replayed dispatch is rejected; a post-fence ingest is rejected; a returned branch that edits tests/verifier/lockfiles is refused by input pinning; the scrubber test covers host identifiers and remote paths; a per-host attempt/cost ledger exists; dispatch concurrency and SSH timeouts are bounded | All six drills recorded and independently reviewed, **and** no drill found a silent pass. Any silent pass keeps Option B refused regardless of D1/D2 status |

All thresholds above are **proposal-level review triggers**, not commitments: they
exist so a future "is it time?" question has a numeric answer instead of a debate.
None of them relaxes §11.

## 11. Explicit "do not do" list (permanent for M6)

* No public/internet listener, no `allow_non_loopback` enablement in this cycle.
* No SQLite (or WAL) on networked storage, no multi-writer DB, no DB replication.
* No remote approval casting; no remote lease/leadership.
* No shared home directories or synced project folders as an artifact channel.
* No k8s/container orchestration substitution — out of scope by roadmap.
* No implementation code, dependencies, schema migrations, or config keys as part
  of this RFC.

Added 2026-11-29 from the §6A adversarial review (each item names its finding):

* No SSH agent forwarding, no shared broker key, and no dispatch credential that
  can write a protected base or a tag; each enrolled host gets its own
  forced-command key (F01/F02).
* No verification input may come from the returned branch: tests, verifier code,
  harness config and lockfiles are read from the pinned CEO base, and any diff
  touching them is high-risk and needs human review (F03).
* No recursive submodule fetch, no hook execution, and no unbounded object/ref
  size on ingested refs (F05).
* No host preference, routing override or operator convenience may override a
  router decision; no high-risk-tagged task is dispatched remotely until D3's
  host-locality enforcement is reviewed (F10).
* No remote-supplied prose or image may be rendered as approval content;
  approval surfaces show only locally computed commit/diff digests (F08).
* No remotely triggered Wake, and no dispatch without a locally minted
  idempotency tuple (attempt id + task version + brief digest + leader epoch) (F09).
* No unpinned remote install and no pipe-to-shell bootstrap; the enrolled
  toolchain is proven by image digest and hash-locked dependencies (F12).

## 12. Verdict

**No change. No public listener.**

**Recommendation: Option A — no change — until the gap gates in §9/§10 are met.**
This RFC provides the required threat model, protocol options, failure scenarios,
migration staging, rollback paths, and the explicit "no change" option. If a future
objective proves a measured bottleneck (GAP-1), the first candidate is the boring
one: SSH-brokered, artifact-only, authority-local Option B — with everything else
this document refuses still refused.

**Mapping to §9 (added 2026-11-29):** the four items below are the *gate set* that
§9's six conditions consolidate into — **GAP-1 + GAP-7 + credential design + budget**
(items 1–4; item 1 also carries §10 D1's "remote arm ≥ single-host baseline"
comparison, i.e. the GAP-2 benefit test). §9 conditions 3 and 6 do not become
separate gates: condition 3's upstream acceptances are already resolved (§3.3), and
condition 6 is a standing property. GAP-4's real cloud forward dispatch and GAP-6's
long-run operational data are **pre-implementation / pilot-period evidence**: they
are collected inside a bounded pilot, not demanded before reopening the decision.

**Reopening checklist (all four required; reviewed 2026-11-29):**

1. **GAP-1 evidence** — a dated operational artifact showing sustained single-host
   contention under the numeric triggers in §10 D1 (or an equivalent, reviewed
   telemetry set). Single-run wall-clock numbers do not qualify.
2. **Second-party threat review** — an independent **human / organisational** review
   of §6 recorded, with findings dispositioned (currently GAP-7 OPEN). The
   2026-11-29 model-assisted adversarial pass in §6A does **not** satisfy this
   item.
3. **Credential design** — a reviewed custody/rotation design plus one recorded
   revocation drill (D2).
4. **Budget approval** — a written, approved budget for the bounded pilot (cloud
   worker or equivalent), with named owner, cap and expiry.

Absent all four, the answer stays **No change. No public listener.** No part of this
document authorizes a listener, a credential, a dependency, or a code change.

**Model-assisted review (2026-11-29, §6A).** An independent, different-vendor model
(`deepseek-flash`, via OpenCode) red-teamed §4–§8 and produced **17 findings — 9 High,
6 Medium, 2 Low** — against Options B and C. None of them makes Option A worse, and
several make B/C more expensive than §4 implies, so **模型辅助评审未改变 no-change**:
the verdict remains **No change. No public listener.** This is explicitly *not* a
second-party security review; `GAP-7 remains OPEN` and reopening item 2 above is
still unmet. Text revisions adopted from the review are confined to §6A, §7 rules 3–4,
§10 (D2/D4 extended, D7/D8 amended/added), §11 and this section.

---
*Drafted 2026-11-22 from `main` @ `fca82c8`. Evidence pins: M0 review §9.6 (M6-05
row), §9.6 exit gate, §12.25/12.27/12.29 status notes, and the module docstrings of
`leader.py`, `storage.py`, `api/config.py`, `herdr_adapter.py`, `providers.py`,
`router.py`, `briefs.py`, `diagnostics.py`, `experiment.py`. All statements about
unavailable evidence are marked GAP-*; nothing in this file claims unmeasured
benefit.*

*Reviewed 2026-11-29 from `main` @ `85845de` against §12.45–§12.57 (cites
§12.45/§12.47/§12.48/§12.51–§12.57; was labelled "§12.51–§12.57"). Added §3.3,
recomputed the §3.2 gap table, §9 conditions and §10 triggers; verdict unchanged —
**No change. No public listener.** No code, tests, configuration or other documents
were changed by this review.*

*Adversarial review appended 2026-11-29:* §6A records an independent **model-assisted**
red-team pass (reviewer `deepseek-flash`, a different vendor, via OpenCode) over
§4–§8. It is **not** a human second-party security review; **GAP-7 remains OPEN**.
Revisions adopted from it touch only §6A, §7 rules 3–4, §10 (D2/D4/D7 amended, D8 added),
§11 and §12; the verdict is unchanged and nothing in this document authorizes a
listener, a credential, a dependency, or a code change.*
