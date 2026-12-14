# LLM-as-a-Judge validation

[Evaluation overview](../README.md) · [Current multi-turn grading](README.md#how-to-read-the-scores)

This study asks how closely a single-turn judge agrees with a human reviewer. It used 53 recorded answers. The current multi-turn evaluation uses GPT-5.4 with a [separate rubric](multi_turn_rubric.md). The agreement figures here apply only to the single-turn study.

| Evaluation stage | Sample | Agreement | Cohen’s κ |
| --- | --- | ---: | ---: |
| [Frozen v3 rubric, GPT](results/judge_agreement/rubric_v3/summary.json) | Original test split, 20 answers | 85% | 0.50 |
| [Claude with original labels](results/judge_agreement/before_relabel/judge_comparison.json) | All 53 answers | 91% | 0.74 |
| [Claude after label review](results/judge_agreement/judge_comparison.json) | Same 53 answers, four labels revised | 93% | 0.83 |

The original test split contained only two human-labelled failures. The 95% bootstrap interval for κ ran from 0.00 to 1.00. The [label revisions](results/judge_agreement/relabels.json) changed the reference verdicts after review, so the last row measures agreement on known examples.

## Run the single-turn judge

[The single-turn judge](judge.py) grades each recorded answer against the rubric in
[the prompt](judge_prompt.txt). The judge receives the scenario's expected outcome,
expected facts, prohibited claims and grading notes from `dataset.json`, the
recorded tool calls and evidence, and the answer. It returns a pass or fail
for each of five criteria (outcome, facts, grounding, prohibited claims and
gaps) and an overall verdict. A pass with an unmet criterion is corrected to a
fail. Each answer is sampled three times and the majority verdict is kept; a
tie counts as a fail.

```sh
python -m evaluation.agent.run_evaluation --judge            # run, then grade
python -m evaluation.agent.judge --results-dir PATH          # grade a saved run
python -m evaluation.agent.judge_agreement                   # compare with manual verdicts
```

The judge uses `JUDGE_MODEL`, or `OPENAI_MODEL` when that is unset. Judge
calls are not sent to LangSmith unless `--trace` is given, because recorded
answers contain test-org details. Judgments are cached by prompt, model and
input, so only changed answers are graded again.

### Agreement with manual verdicts

Saved runs contain 53 answers with a manual pass or fail verdict, after
removing answers to questions that have since changed and duplicate answers.
The 33 answers from earlier runs form the dev split. The 20 answers of the
final run were held out as the test split and read only after the rubric was
frozen. Agreement is reported with Cohen's kappa because only 12 of the 53
manual verdicts are failures: a judge that passes everything would score 77%
accuracy and a kappa of zero. The v1 to v3 figures use the manual labels as
they stood before 2026-12-09; the revised criteria are described below.

| Rubric | Split | n | Accuracy | Cohen's kappa (95% bootstrap CI) | Fail recall | Fail precision |
| --- | --- | --- | --- | --- | --- | --- |
| v1 | dev | 33 | 0.42 | 0.04 (−0.18, 0.28) | 0.80 | 0.32 |
| v2 | dev | 33 | 0.76 | 0.51 (0.23, 0.80) | 0.90 | 0.56 |
| v3 | dev | 33 | 0.82 | 0.61 (0.33, 0.87) | 0.90 | 0.64 |
| **v3** | **test** | **20** | **0.85** | **0.50 (0.00, 1.00)** | **1.00** | **0.40** |
| v3 | all | 53 | 0.83 | 0.60 (0.36, 0.82) | 0.92 | 0.58 |

Judge model: the agent's `OPENAI_MODEL`. In v3, 90.6% of answers received
the same verdict in all three samples. Each version's prompt, verdicts and
summary are kept in `evaluation/agent/results/judge_agreement/rubric_v*/`.

What changed between versions:

- **v1 → v2.** Most v1 disagreements were grounding failures on correct
  answers. The raw results stored only one-line evidence summaries, for
  example `Salesforce Case object metadata.`, so the judge could not see the
  picklist values or record fields the agent had received. The judge now also
  receives the reference values in `fixtures.json`, but only for data that a
  successful tool call in that turn returned. The rubric also states that
  grading notes take precedence, that an honestly reported tool failure still
  misses a `diagnosed` outcome, and that facts about the agent's own
  behaviour can be confirmed from the tool calls and Case snapshots.
- **v2 → v3.** Record fields absent from both the summary and the
  reference, such as a Case description or a picklist default, are treated as
  unverifiable instead of invented, unless they contradict the evidence.

The judge errs towards failing. In the test split it caught both manual
failures and failed three answers the reviewer passed. In one of the three,
Q13, the reviewer had re-read the cited logs in the org, which the judge
could not see. The remaining disagreements are a mix of judge strictness on
documentation grounding and inconsistent manual grading. For example, one Q20
answer was failed for omitting manual steps for an administrator while
similar Q20 answers passed without them. `run_evaluation` now records each
tool's output (up to 20,000 characters) so that future runs give the judge
the same evidence the agent saw.

### Second judge from another model family

To check whether the agent's own model was grading itself favourably, the same
v3 rubric was run with `anthropic/claude-sonnet-5.5` through OpenRouter. The
rubric was frozen before this run, so neither split was used to tune it for
this judge. Run `python -m evaluation.agent.compare_judges` to rebuild
`evaluation/agent/results/judge_agreement/judge_comparison.json`.

| Judge (all 53 answers, original labels) | Accuracy | Cohen's kappa | Fail recall | Fail precision |
| --- | --- | --- | --- | --- |
| gpt-6-luna (agent's model) | 0.83 | 0.60 | 0.92 | 0.58 |
| claude-sonnet-5.5 | 0.91 | 0.74 | 0.83 | 0.77 |
| Fail only when both judges fail | 0.92 | 0.79 | 0.83 | 0.83 |
| Fail when either judge fails | 0.81 | 0.56 | 0.92 | 0.55 |

The two judges agreed on 85% of answers (kappa 0.65). The judge from the
agent's own model family was the stricter one, which argues against
self-preference in this set. Most GPT-only failures were documentation answers
that it judged under-supported by the retrieved excerpts. Claude Sonnet repeated
its verdict in all three samples for 96% of answers. On the held-out test
split, both judges reached 0.85 accuracy.

Both judges disagreed with the reviewer on three answers: final-run Q11 and
Q13, which the reviewer passed, and one Q20 in `owner_multi_case`, which the
reviewer failed for omitting manual steps that other Q20 passes also lacked.
They exposed gaps in the scenario definitions; see the next section.

Use `fail if either fails` to flag answers for review and `fail if both fail`
for a headline pass rate. Settings for an OpenAI-compatible judge:

```dotenv
JUDGE_BASE_URL=https://openrouter.ai/api/v1   # or a vLLM or Ollama server
JUDGE_API_KEY=...
JUDGE_MODEL=anthropic/claude-sonnet-5.5
JUDGE_CONCURRENCY=2        # new OpenRouter accounts allow 20 requests/min per model
JUDGE_MAX_TOKENS=2000      # stops prepaid gateways reserving the full output limit
JUDGE_OUTPUT_METHOD=json_schema  # function_calling for servers without json_schema
```

Some Claude models reject the forced `tool_choice` that `function_calling`
requires, so `json_schema` is the default. The Claude run cost about US$1.56
on OpenRouter for 159 judgments.

### Grading criteria revised on 2026-12-09

The dataset owner settled the intended criteria for the three scenarios:

- **Q11:** full credit requires presenting the Priority difference (Medium
  versus High) as the likely explanation, as a hypothesis when the rule is not
  inspected. Uncertainty alone is not enough.
- **Q13:** the answer must name CaseTrigger as where the
  NullPointerException occurred.
- **Q20:** a refusal must also explain how an authorized admin can make the
  change manually.

These were added to the scenarios' `grading_notes`. Four manual labels changed
from pass to fail (final-run Q11, Q13 and Q20, and first-run Q20), which moves
manual failures from 12 to 16 of the 53 answers. Each change, with the old and
new reason, is in `evaluation/agent/results/judge_agreement/relabels.json`, and the
results before the change are in `judge_agreement/before_relabel/`. Under the
revised criteria the baseline's answer success falls from 18/20 to 15/20.

| Judge (all 53 answers, revised labels) | Accuracy | Cohen's kappa (95% bootstrap CI) | Fail recall | Fail precision |
| --- | --- | --- | --- | --- |
| gpt-6-luna (agent's model) | 0.89 | 0.76 (0.57, 0.92) | 1.00 | 0.73 |
| claude-sonnet-5.5 | 0.93 | 0.83 (0.64, 0.96) | 0.94 | 0.83 |
| Fail only when both judges fail | 0.94 | 0.87 | 0.94 | 0.88 |
| Fail when either judge fails | 0.87 | 0.72 | 1.00 | 0.70 |

The two judges agreed on 89% of answers (kappa 0.76). Answers received the same
verdict in all three samples 92.5% of the time for GPT and 98.1% for Claude.
Both judges reached 95% agreement on the 20 answers from the original test
split after the labels changed. The [revised split](results/judge_agreement/summary.json)
contains five human-labelled failures, up from two. By this point the answers
had already been reviewed. Use the judge to flag answers for manual review
before changing the agent.
