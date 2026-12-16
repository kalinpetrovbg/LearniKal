# Pilot prompt follow-up and release gate

The pinned 150-question English Python 3.11 pilot was inspected in full
at main `ef6f20c`. This follow-up reviews the public prompts only.
The marking key and item-level results from the prior two reviews are private
and were not available in the repository. No candidate is promoted on
the strength of this inspection. The earlier comparison remains 35 clean
in both AI screens, 61 disagreements, and 54 flagged by both.

## Targeted wording checks

Review these cases with the private reference and rubric before approval.
These are examples of concerns, not a complete list of the earlier flags.

| Item | Concern to resolve |
| --- | --- |
| py.iterators.exhaustion.4.1 | Ownership and intended use of the remaining stream are not specified; accept alternatives or constrain the scenario. |
| py.iterators.exhaustion.4.3 | Distinguish an iterator of already parsed JSON values from a raw character stream; clarify what counts as a read. |
| py.exception_handling.scope.3.2 | Specify indexed access to an empty list rather than an unspecified lookup operation. |
| py.exception_handling.scope.5.1 | Clarify the error categories and retry budget; permanent failures should not imply indefinite retry. |
| py.mutability.aliases.5.2 | Clarify the runtime and synchronization assumptions, and accept multiple safe publication designs where appropriate. |
| py.mutability.copying.4.3 | Clarify the lifetime of sharing and whether later mutation is permitted. |
| py.mutability.copying.5.3 | State ownership assumptions for the open file and cache or accept defensible alternatives. |
| py.context_managers.protocol.1.3 | Check that the key accepts equivalent truthiness explanations, not just one literal spelling. |
| py.context_managers.composition.4.2 | Clarify which results and resource lifetimes the learner is reasoning about. |

Keep the original pinned question JSON unchanged until the corresponding
private key is reconciled. Edits require a new revision and review, not a
silent change to a previously assessed question.

## Remaining release evidence

- Run the independent blind review of the private key for all 150 questions.
- Reconcile disputed references, objectives and rubric scores; verify supplied
  examples separately. Obtain independent human review as specified by the pilot.
- Calibrate the restricted automatic path on held-out human-labeled conceptual
  fixtures. Do not reuse the pilot or the three original negative controls
  as sufficient evidence.
- Stage and approve only the bounded verified subset. No live publication,
  human acceptance, or paid review execution is claimed by this follow-up.
