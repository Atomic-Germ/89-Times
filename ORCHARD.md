# ORCHARD.md — RetroTV continual fine-tuning orchard plan

This document sketches a long-running LoRA training pipeline for RetroTV using
an orchard metaphor inspired by the leaf / tree lifecycle in
`example-guitarstring`.

The goal is to let the system keep learning over time without endlessly
mutating one adapter until it drifts, regresses, or catastrophically forgets.

---

## 1. Metaphor → system mapping

| Metaphor | Meaning in RetroTV |
|---|---|
| Seed | A fresh generation root. Usually created by a periodic full refresh. |
| Leaf | One LoRA adapter produced by one training run on one curated dataset slice. |
| Branch | A logical grouping of leaves by topic/time/style. Optional in v1; tags first. |
| Tree | A consolidated adapter version for one generation. |
| Orchard | The full registry of seeds, leaves, trees, datasets, evals, and manifests. |
| Compost | Pruned or quarantined leaves that should not be promoted. |

Core rule:

> Leaves may only be consolidated into a tree if they grew from the same seed.

This is the technical invariant behind the metaphor: merged LoRA adapters must
share a common parent base model / generation.

---

## 2. Why this exists

Today, RetroTV can:
- collect successes into a dataset
- analyze token lengths
- pre-split long examples
- train a LoRA adapter
- resume from the latest checkpoint

That is a strong start, but continual improvement still needs a lifecycle. If
we only keep resuming one adapter forever, we risk:
- recency bias
- regression in older capabilities
- difficulty rolling back bad updates
- unclear provenance of what changed and why

The orchard model addresses that by:
- isolating new learning into leaves
- evaluating leaves before promotion
- periodically consolidating good leaves into trees
- occasionally planting a new seed from a parent tree

---

## 3. Design goals

1. **Avoid endless mutation of one adapter**
2. **Support incremental learning without immediate forgetting**
3. **Keep every training artifact inspectable and reversible**
4. **Make promotion explicit rather than automatic**
5. **Allow periodic generation resets via seed planting**
6. **Stay model-agnostic and avoid machine-specific hacks**

Non-goals for v1:
- automatic multi-model orchestration
- online RL / bandit scheduling
- deeply hierarchical branch artifacts
- hidden auto-promotion

---

## 4. Core invariants

These rules should be encoded in code and metadata, not just docs.

### 4.1 Generation invariants
- Every leaf belongs to exactly one `generation_id`.
- Every generation points to exactly one `seed_id`.
- All leaves in a generation must share:
  - the same effective base model
  - compatible LoRA target tensor shapes
  - compatible merge format

### 4.2 Consolidation invariants
- Never consolidate leaves across generations.
- Never consolidate quarantined leaves.
- Never auto-promote a newly consolidated tree without evaluation.
- Consolidation should be reproducible from registry state + manifests.

### 4.3 Evaluation invariants
- Every leaf gets at least a smoke test before it is eligible for consolidation.
- Every tree gets a regression probe pass before it is eligible for promotion.
- Probe suites must be versioned.

### 4.4 Seed invariants
- A new seed starts a new generation.
- Once a new generation exists, new leaves attach to that generation only.
- Old generations remain readable and rollbackable.

---

## 5. Orchard architecture

### 5.1 Stages

#### Stage A — Harvest
Collect successful games into the persistent dataset.

Current source:
- `~/.retrotv/datasets/user_successes.jsonl`

Future additions:
- explicit user ratings
- topic tags
- failure→fix exemplars
- imported gold-standard examples

#### Stage B — Soil preparation
Analyze and prepare a training slice before training.

Inputs:
- target model tokenizer
- current dataset
- training config

Outputs:
- filtered / validated train+valid data
- token analysis report
- chunked text dataset when needed
- dataset manifest snapshot

Current commands already aligned with this stage:
- `dataset analyze`
- `dataset train`

#### Stage C — Leaf growth
Train one LoRA adapter from one prepared slice.

Outputs:
- adapter artifact
- run logs
- config snapshot
- dataset manifest link
- training metrics

This is the unit of new learning.

#### Stage D — Leaf evaluation
Run smoke tests and fixed probes.

Suggested checks:
- compile sanity
- launch sanity
- quick runtime crash check
- prompt-following sanity
- regression probe set vs active tree

Outcome:
- keep as `leaf`
- mark `quarantined`
- mark `pruned`

#### Stage E — Tree consolidation
Merge a set of high-quality leaves into a versioned tree.

Suggested strategy:
- <= 5 leaves: weighted average
- > 5 leaves: TIES merge or similar conflict-aware merge

Outcome:
- `tree gN/vM`
- merged leaves marked `consolidated`

#### Stage F — Promotion
A tree becomes active only after:
- passing probes
- meeting quality threshold
- not regressing past a configurable margin

#### Stage G — Seed planting
Occasionally start a new generation by producing a new seed.

Two supported approaches:
1. **Fused seed** — fuse a parent tree into a new base model
2. **Replay-grown seed** — grow a new seed from a curated replay corpus

Recommended default: replay-grown seed when possible.

---

## 6. Artifact model

### 6.1 Dataset snapshot manifest
Each training run should freeze the exact dataset slice used.

Suggested fields:
- `dataset_id`
- `created_at`
- `source_dataset_path`
- `source_entry_ids`
- `train_examples`
- `validation_examples`
- `dataset_format`
- `max_seq_length`
- `chunk_overlap`
- `overlong_examples`
- `chunked_examples`
- `token_stats`
- `token_report_path`
- `generation_id`
- `seed_id`

### 6.2 Leaf manifest
Each leaf should have a machine-readable metadata file.

Suggested fields:
- `leaf_id`
- `generation_id`
- `seed_id`
- `parent_tree_id` (optional)
- `base_model`
- `adapter_path`
- `dataset_id`
- `training_config`
- `status` = `leaf|consolidated|pruned|quarantined`
- `train_loss_final`
- `val_loss_final`
- `smoke_score`
- `probe_score`
- `created_at`
- `notes`
- `tags`

### 6.3 Tree manifest
Suggested fields:
- `tree_id` (e.g. `g1-v3`)
- `generation_id`
- `seed_id`
- `base_model`
- `merge_strategy`
- `source_leaf_ids`
- `quality_summary`
- `probe_score`
- `promoted` (bool)
- `created_at`

### 6.4 Seed manifest
Suggested fields:
- `seed_id` (e.g. `g2-seed`)
- `generation_id`
- `parent_generation_id`
- `parent_tree_id`
- `seed_strategy` = `fused|replay_grown`
- `base_model_path`
- `replay_manifest_path`
- `created_at`

---

## 7. Proposed filesystem layout

```text
~/.retrotv/orchard/
├── registry.json
├── active.json
├── seeds/
│   ├── g1/
│   │   └── seed.json
│   └── g2/
│       └── seed.json
├── leaves/
│   ├── g1/
│   │   ├── leaf_20260409_001/
│   │   │   ├── adapter/
│   │   │   ├── meta.json
│   │   │   ├── eval.json
│   │   │   └── dataset_manifest.json
│   │   └── ...
├── trees/
│   ├── g1/
│   │   ├── v1/
│   │   │   ├── adapter/
│   │   │   ├── meta.json
│   │   │   └── eval.json
│   │   └── v2/
├── datasets/
│   ├── snapshots/
│   └── reports/
└── evals/
    ├── probes/
    └── results/
```

If we want a lower-friction v1, we can nest this under the existing training
output directory and migrate later.

---

## 8. Command sketch

### 8.1 Existing / near-existing
- `dataset analyze`
- `dataset train`
- `dataset train resume`
- `dataset train status`
- `dataset train logs`
- `dataset train stop`

### 8.2 New leaf commands
- `dataset leaf list`
- `dataset leaf inspect <id>`
- `dataset leaf eval <id>`
- `dataset leaf prune <id>`
- `dataset leaf quarantine <id>`

### 8.3 New tree commands
- `dataset tree list`
- `dataset tree consolidate`
- `dataset tree dry-run`
- `dataset tree inspect <id>`
- `dataset tree eval <id>`
- `dataset tree promote <id>`
- `dataset tree rollback <id>`

### 8.4 New seed commands
- `dataset seed list`
- `dataset seed inspect <id>`
- `dataset seed plant`
- `dataset seed promote <id>`

Branch commands can wait until branching becomes a real artifact rather than a
metadata tag.

---

## 9. Evaluation plan

### 9.1 Smoke tests
Each leaf should be checked against a small fixed prompt set and scored for:
- compilation success
- launch success
- immediate crash rate
- script shape sanity

### 9.2 Probe set
Suggested first probe prompts:
- `Create Pong`
- `Create Breakout`
- `Create Snake`
- `Create SpaceInvaders`
- `Create Tetris`
- one platformer prompt
- one physics-heavy prompt
- one UI/polish prompt

Metrics can start simple:
- compile pass rate
- crash-free launch rate
- median runtime before exit
- rough prompt adherence

### 9.3 Regression gate
A new leaf or tree should not be promoted if it materially regresses versus the
currently active tree on the fixed probe set.

---

## 10. Consolidation policy

### 10.1 Eligible leaves
A leaf is eligible for consolidation when:
- `status == leaf`
- same `generation_id`
- probe score above threshold
- no quarantine flag
- adapter tensors present and readable

### 10.2 Merge strategy
Borrow from GuitarString:
- small set → weighted average
- larger set → TIES merge

Weight candidates by a quality score derived from:
- validation loss
- smoke / probe results
- amount of data used
- optional recency dampening

### 10.3 Promotion policy
After tree creation:
1. evaluate tree
2. compare to active tree
3. if acceptable, mark promoted in `active.json`
4. leave previous tree available for rollback

---

## 11. Seed planting policy

### 11.1 When to plant a new seed
Possible triggers:
- dataset size doubled since last seed
- too many leaves accumulated in one generation
- repeated evidence of regression/conflict during consolidation
- tree quality plateaued
- adapter family becoming too entangled to reason about

### 11.2 Seed strategies

#### A. Fused seed
- fuse active tree into a standalone model
- new generation trains against that fused root

Pros:
- straightforward

Cons:
- accumulates drift across generations

#### B. Replay-grown seed
- curate a replay corpus from:
  - anchor examples
  - best recent leaves
  - representative older examples
- train a new generation root from a clean base

Pros:
- cleaner generation resets
- better forgetting control

Recommended long-term strategy: **Replay-grown seed**.

---

## 12. Incremental training policy

Question: do we always retrain on the whole dataset, or can we train
incrementally?

Answer: both, but with different purposes.

### Use incremental leaf growth for:
- quick incorporation of new examples
- experimentation
- small updates
- ongoing daily learning

### Use full refresh / seed planting for:
- long-term cleanup
- replay-based stabilization
- reducing accumulated drift
- creating a new coherent generation root

Recommended policy:
- daily / frequent: grow leaves
- periodic: consolidate into a tree
- occasional: plant a new seed

---

## 13. Branches: v1 stance

Branches are useful conceptually, but should be lightweight first.

### v1 branch model
Store branch-like information as tags on leaves:
- `arcade`
- `platformer`
- `shooter`
- `physics`
- `ui-polish`
- `bugfix`

Later, if useful, allow branch-level consolidation as a real artifact.

This keeps v1 from becoming taxonomy-heavy too early.

---

## 14. Suggested implementation phases

### Phase 1 — Orchard registry
Add a registry layer that records:
- leaves
- trees
- seeds
- active promoted tree
- dataset snapshots

Deliverables:
- `orchard_registry.py`
- manifest schemas
- filesystem layout
- list/inspect helpers

### Phase 2 — Leaf evaluation
Add:
- smoke tests
- fixed probe set
- quality score calculation
- leaf quarantine/prune lifecycle

Deliverables:
- `orchard_eval.py`
- probe manifests/results
- `dataset leaf eval`

### Phase 3 — Tree consolidation
Add:
- dry-run selection
- weighted average / TIES merge
- tree manifests
- promotion/rollback

Deliverables:
- `orchard_merge.py`
- `dataset tree consolidate`
- `dataset tree promote`
- `dataset tree rollback`

### Phase 4 — Seed planting
Add:
- new generation creation
- replay manifest support
- seed manifests
- generation boundaries

Deliverables:
- `orchard_seed.py`
- `dataset seed plant`
- generation-aware registry behavior

---

## 15. Parallel work plan (up to 3 team members)

This project can be split into three largely parallel tracks after a brief
alignment pass on schemas and filesystem layout.

### Team member 1 — Registry + manifests
**Scope**
- orchard registry
- manifest schemas
- active tree pointer
- list/inspect commands
- migration-safe filesystem layout

**Suggested outputs**
- `orchard_registry.py`
- registry JSON schema
- `dataset leaf list`
- `dataset tree list`
- `dataset seed list`
- inspect commands

**Dependencies**
- none beyond finalizing schema shape with the other two tracks

### Team member 2 — Evaluation + quality gates
**Scope**
- smoke tests
- probe prompts
- eval result schema
- quality scoring
- quarantine/prune flow

**Suggested outputs**
- `orchard_eval.py`
- probe suite files
- `dataset leaf eval`
- quality score function
- regression threshold config

**Dependencies**
- registry schema to persist results

### Team member 3 — Consolidation + generation flow
**Scope**
- leaf selection
- dry-run consolidation
- merge implementation
- promotion/rollback
- seed planting design stubs

**Suggested outputs**
- `orchard_merge.py`
- `dataset tree consolidate`
- `dataset tree promote`
- `dataset tree rollback`
- seed planning API stubs

**Dependencies**
- registry path conventions
- evaluation score availability

### Coordination points
1. Agree on manifest fields before parallel implementation starts.
2. Agree on generation invariants and adapter compatibility checks.
3. Agree on command names and output format.
4. Merge behind feature flags or hidden commands until all three tracks are usable.

---

## 16. Recommended first slice

If we want the biggest payoff with the least risk, build in this order:

1. **Registry + manifests**
2. **Leaf evaluation**
3. **Dry-run consolidation**
4. **Real consolidation + promotion**
5. **Seed planting**

That gives us value early without forcing the whole orchard at once.

---

## 17. Success criteria

We should consider the orchard v1 successful when RetroTV can:
- train multiple leaves over time without overwriting one adapter forever
- inspect every leaf and tree with clear provenance
- reject bad leaves before promotion
- consolidate good leaves into versioned trees
- roll back to a previous active tree
- define a clean path for future seed planting

---

## 18. Open questions

1. What exact probe suite best represents RetroTV's capabilities?
2. Should leaves store only run-local metrics, or also comparative metrics vs active tree?
3. Should tree promotion be manual-only in v1?
4. Do we want a separate orchard root now, or keep everything under the existing training output dir first?
5. When seed planting arrives, do we want fused seeds first for simplicity, or replay-grown seeds first for long-term health?

---

## 19. Recommendation summary

- Use the current training flow as the **leaf growth engine**.
- Add a registry so leaves become first-class artifacts.
- Add evaluation before promotion.
- Consolidate good leaves into versioned trees.
- Keep seed planting as a planned Phase 4 feature.
- Avoid branch artifacts in v1; use tags first.

In one sentence:

> New learning grows as leaves, stable behavior lives in trees, and long-term memory survives by periodically planting a new seed from a curated parent tree.
