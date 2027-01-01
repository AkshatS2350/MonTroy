# SIM-003 — JSON strategy rules

Status: rule backend and browser editor implemented. The editor exports the same
version 1.0 contract used by the interpreter.

With the gateway running, open `/rule-builder` in your browser. Choose a custom
rule, SMA crossover, or buy-and-hold template. Set the instrument, allocation and
cash buffer. Add or remove entry and exit conditions, then validate and download
the JSON. Importing a strategy runs the same server validation before applying it
to the form. Editing invalidates the previous download until you validate again.
Run exported rules with `run_rule_strategy` as shown below.

## Version 1.0 contract

`packages.strategy_rules` provides `StrategySpec`, `parse_strategy_spec`,
`predefined_spec` and `run_rule_strategy`. Specs are immutable validated models;
unknown fields, unsupported versions/operators, invalid ranges, booleans or
fractions in integer fields, and malformed operand shapes are rejected before
the runner is invoked. JSON text is limited to 65,536 UTF-8 bytes. Models supplied
directly are revalidated, including copies created without validation.

Common fields are `schema_version` (default `1.0`), `kind`, `instrument_id`,
integer `allocation_percent` (0–100, default 100), and integer
`cash_buffer_percent` (0–20, default 2). Instruments must be nonblank and at most
64 characters. Account, snapshot and strategy instrument identity must agree.

- `kind: buy_and_hold` has no entry/exit conditions. It preserves the existing
  one-attempt first-close policy, including no retry after rejection.
- `kind: rules` requires 1–16 entry conditions and allows 0–16 exit conditions.
  All conditions in the applicable list must match (logical AND). Entry applies
  only while flat; exit applies only while holding. An omitted/empty exit list
  keeps the position. There is no implicit end-of-data liquidation.

Each condition has `left`, `operator`, and `right`. Operands are:

| Shape | Meaning |
| --- | --- |
| `{"kind":"close"}` | Latest visible closed price |
| `{"kind":"sma","period":10}` | Exact average of the last 10 closed prices; integer period 1–10,000 |
| `{"kind":"constant","value":125,"scale":2}` | Exact price 1.25; nonnegative portable integer value, scale 0–9 (default 0) |

Operators are `gt`, `gte`, `lt`, `lte`, `eq`, `crosses_above`, and `crosses_below`.
All prices normalize with exact rational arithmetic. A cross requires the
previous closed sample as well as the current sample: above means previous
left <= right and current left > right; below reverses these inequalities.
Current equality does not cross. Missing SMA/previous inputs produce HOLD with
reason `warm_up`; no padding or future samples are used.

A matching level condition can retry on a later close after rejection. A cross
only matches on the crossing close. Existing holdings prevent repeated entry;
SELL closes all units through the unchanged runner. Sizing, buffering, fees,
next-open settlement, expiry and risk outcomes retain the existing contracts.
Rules cannot execute code, look ahead, short, leverage or rebalance.

## Use

```python
from packages.strategy_rules import predefined_spec, run_rule_strategy, StrategySpec

spec = predefined_spec("sma_crossover", "DEMO", fast=10, slow=30)
text = spec.model_dump_json()
result = run_rule_strategy(snapshot, text, account=account)
schema = StrategySpec.model_json_schema()
```

`predefined_spec` supports `buy_and_hold` and `sma_crossover`. It validates
fast/slow with the existing built-in configuration rules. The SMA template emits
ordinary entry/exit conditions. JSON SMA periods have an explicit upper bound of
10,000. See the [complete example](examples/sma-crossover-v1.json).

`RuleStrategy` implements the same initialize/observe/decide/reset/dispose
protocol as the named strategies. `run_strategy_instance` is the generic runner
entry point for a constructed implementation. Replay and settlement contain no
rule-specific execution path. Rule decision reasons identify entry/exit rules;
they are not intended to equal built-in strategy reason strings.

## Verification and remaining scope

Editor route tests cover served assets, template round trips through the execution
parser, and invalid or oversized uploads. The browser run verified the SMA JSON
download and reimport, edit invalidation, keyboard focus after row removal,
missing-condition feedback, and buy-and-hold at the 64-character instrument
limit. At 390 px, both rule and buy-and-hold layouts fit without horizontal page
scrolling. The preview reserves its height so validation keeps file actions in
place. Pointer press feedback honors reduced motion, and keyboard feedback is
immediate.

Tests compare predefined JSON and named strategy results across buffers and
gap/rejection scenarios; check exact mixed-scale prices, warm-up, equality and
crossing boundaries; verify AND/exit behavior and rejection retry; and reject
malformed specs before execution. Lifecycle, zero allocation and empty-data
cases are included.

The editor supports the version 1.0 operators and AND conditions. Replay execution
uses the Python API. OR and nested conditions, extra indicators, session storage
and RL remain separate work.
