# Business-Logic Recovery and Target Contract

## Evidence and coverage

| Logic | Object kind | Explorer | Count | Disposition coverage | Unresolved |
|---|---|---|---:|---|---|
| Scripts | `scripts` | script |  |  |  |
| Calculated fields | `tables` | table |  |  |  |
| Field validation/auto-enter | `tables` | table |  |  |  |
| Custom functions | `custom-functions` | function |  |  |  |
| Value lists | `value-lists` | value list |  |  |  |
| Conditional formatting | `layouts` | layout |  |  |  |
| Hide-object rules | `layouts` | layout |  |  |  |
| Triggers and buttons | `layouts` | layout |  |  |  |
| Custom menu overrides | `custom-menus` | menu |  |  |  |
| File triggers | `file` | file |  |  |  |
| Security predicates/restrictions | `privilege-sets` | security |  |  |  |

Every source identity (an object file, or a field or layout rule inside it) must map to a target rule/operation/presentation behavior, an approved retirement, a duplicate/contextual occurrence retained elsewhere, or `unresolved`. A script-only document is incomplete.

## Domain invariants and operations

| Domain/rule id | Plain-language invariant | Started by | Preconditions/inputs | Reads | Writes/found-set scope | Error/exception behavior | Object files | Open question |
|---|---|---|---|---|---|---|---|---|
|  |  | button / field trigger / layout trigger / menu / file open / schedule / other script |  |  |  |  |  |  |

Split this table by domain when it runs past a few dozen rows. An auto-enter calculation that sets a status or other domain value on every change is a rule; list it here, not only under calculations.

For a rule that deletes records (a script step, button, portal or menu), name the child records the delete also removes:

- Find them in the relationship rows (`explorers/graph/csv/relationships/`). The side in `cascade_delete` is the child: its records are deleted when a matching record on the other side is deleted.
- Check every occurrence of the parent's base table, not only the one the script uses.
- Follow the chain: a deleted child deletes its own children.
- `Truncate Table` does not delete related records, even when the relationship is set to. Say which children it leaves.

Before a rule cites a script step, check what the step works with:

- For each variable, find where it is set. A `$` variable is set only in the same script: by a `Set Variable` step, by another step that stores its result in it, or inside a calculation (`Let`, a custom function). A value from the caller arrives through `Get ( ScriptParameter )` or a `$$` variable, which any script or calculation in the same file can set.
- When nothing sets the variable, it is empty. Write what the step does with an empty value, and add an open question.
- A wrapper script's rule comes from the scripts it calls, in order, with the parameters it passes. When a rule cites a called script, read its callers too: a wrapper can do work before or after it that changes the rule.

## Target ownership

| Rule/operation | Server-domain/query/job/adapter/client | Interface | Transaction/concurrency | Authorization | Audit | Semantic tests |
|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |

Persistent invariants remain server-owned even when a FileMaker layout/field trigger invokes them. UI validation/visibility can mirror server behavior but cannot be the only enforcement point.

## Script dispositions

| Object file | Folder/name | Effects and evidence | Target owner/operation | Keep/replace/retire/unresolved | Dependencies/tests |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

Do not retire navigation/startup/trigger-named scripts until field writes, authorization decisions, session initialization, calls, and external effects are traced.

## Calculations and custom functions

| Object file and field id | Context/dependencies | Meaning | Target implementation/signature | Coercion/null/timezone rules | Fixtures |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

Exact formula duplicates retain separate context. A custom function is domain logic only when its body/call sites prove that classification.

## Validation and reference values

| Source rule/value list | Timing/override/stored-display semantics | Target DB/API/UI enforcement | Deliberate strengthening/change | Tests |
|---|---|---|---|---|
|  |  |  |  |  |

## Presentation and workflow signals

| Layout file and object key | Condition | Effect (style or hide) | Domain/security cross-reference | Target behavior |
|---|---|---|---|---|
|  |  |  |  |  |

Conditional formatting and hide rules can reveal states and exceptions; they do not grant server access. Keep every distinct `Format:` and layout context.

## Bulk and integration safety

| Source operation | Reconstructed scope/direction | Secret handling | Retry/idempotency | Target contract | Failure tests |
|---|---|---|---|---|---|
|  |  | managed-secret reference only |  |  |  |

Never translate `Replace Field Contents` to an unqualified update. `Insert from URL` is outbound unless separate receiver evidence exists.

## Ambiguities and conflicts

| ID | Source behavior | Stakeholder description | Conflict/missing evidence | Risk | Required decision/proof |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## Completion gate

- [ ] `catalog_contract.py verify` passes for every explorer.
- [ ] Every logic-bearing catalog row has a disposition.
- [ ] Every tier1 rule cites its object file and step number or field id.
- [ ] Every rule that deletes records names the child records removed through `cascade_delete`, or says there are none.
- [ ] Every tier1 rule names its semantic tests (found-set, null/empty, boundary, unauthorized, error, retry, as they apply). Building the fixtures belongs to the implementation, not to this plan.
