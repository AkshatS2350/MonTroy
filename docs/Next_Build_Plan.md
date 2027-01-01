# MonTroy — Next build plan

This is a proposed implementation sequence based on the current engineering
register. It does not start the listed tracks or change their acceptance status.

## Immediate verification

The skipped extended CI jobs are intentional on push/pull-request events. Run
the existing scheduled/manual extended job before the next integration and
inspect its generated-test and mutation results. The screenshot establishes
passing regular checks, not a successful extended run. Review the coverage
artifacts before adopting any coverage threshold. Preserve existing uncommitted
work and establish a reviewed baseline before splitting implementation.

## Recommended parallel tracks

| Track | Next deliverable | Acceptance evidence | Ownership boundary |
| --- | --- | --- | --- |
| A — SIM-009, integration owner | Specify and implement order/pending/exposure limits and recorded rejection behavior | Independent limit-boundary and atomic-rejection cases; shared stop/market behavior; recording compatibility | Own accounting, simulation, recording version/schema changes and register integration |
| B — AI-006 | Isolated inference runtime with an enforceable deadline and cleanup | A deliberately hung provider returns control within a documented bound; no orphan worker, late order or leaked diagnostics; recovery and supported-OS checks | Own runtime module and model adapter; agree interface before editing; request shared execution changes from A |
| C — SIM-003 | Rule-builder interaction design/prototype against the existing JSON rule schema | Entry/exit editing, validation errors and round-trip examples; explicit supported syntax | Own UI/design files; do not edit execution or JSON contracts without integration-owner agreement |

Use A and B as the first implementation pair. C can proceed as design work;
choose its frontend stack and integration boundary before implementing a new app.
Do not have multiple workers independently edit financial core modules. In a
shared checkout use disjoint files; isolated worktrees make integration easier
when supported. Merge dependency changes sequentially and run integrated checks.

Risk-policy values and timeout budgets need explicit documented decisions before
their acceptance tests. Limits should not silently resize orders, change costs,
cancel stops or reserve balances without an agreed contract. Define pending-order
visibility/cancellation separately where needed rather than implying it exists.

## RL work after the foundations

Define versioned observations/actions (AI-012), chronological data splits
(AI-003), and reward semantics (AI-004). Connect an initial policy through the
common interface to finish the relevant SIM-004 acceptance work, and prove the
training path shares execution semantics for SIM-006. Synthetic integration
fixtures can support early development; they do not establish unseen-market
performance. Verify training-data rights (AI-011) before any training run and
record applicable model/runtime licences.

## Skill deliverable

The reusable project skill is `docs/skills/montroy-backend/SKILL.md`. Its added
guidance covers next-task selection, parallel ownership and integration evidence.
The installable ZIP contains the `montroy-backend` folder. Copy that folder into
`%USERPROFILE%\.codex\skills` to add it to your local skills. It is staged here for
manual installation; this task does not install it globally.
