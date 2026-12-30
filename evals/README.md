# Evals

Evals answer one question: **did this change make the findings better?**

| Eval | Checks | Graded by |
|---|---|---|
| 1. Evidence | Quotes really appear in the reviews they cite | Code |
| 2. Stability | Repeated runs find the same needs | Code |
| 3. Prefilter | The first, rule-based filter doesn't drop real needs | Hand labels |
| 4. Quality | Findings are opportunities, scored with the [rubric](../backend/prompts/opportunity_rubric.md) | Claude as judge |
| 5. Levels | Claude's scores match the user's ratings in the app | Code |
| 6. Keep or drop | The AI filter keeps real needs and drops junk | Code, against an answer key |
| Chat | The assistant proposes the right card, apps and limits | Code |

## What they showed

- **Junk fell from 65% to 11% of findings** after a prompt rewrite (Eval 4: 63 findings before, 18 after). On three apps kept out of tuning, 43% to 0%.
- **Big batches were failing silently.** 8 of 42 test runs came back cut off and looked like "no findings". After the fix, none did.
- **A new filter rule looked better, then mostly didn't hold up.** Good needs wrongly dropped went from 11 to 8 of 43 in tuning, but only 10 to 9 of 39 on held-out categories.

These are small tests with an AI judge, so treat small differences as noise.

## Run them

Two datasets are included: `triage_places_v1` (reviews of five parking, food delivery and pet sitting apps, 90 with answers) and `chat_v1` (saved conversations). The numbers above come from larger sets that aren't in this repo.

These call Claude and cost money:

```bash
# Run the analyzer, then grade Evals 1, 2 and 4
python -m evals.harness --label my-change

# Eval 6: keep or drop
python -m evals.run_analyzer --label places-1 --split dev --repeats 1
python -m evals.triage_score places-1 --dataset triage_places_v1 --misses

# The chat assistant
python -m evals.run_chat --label chat-1
```

This one is free, and compares two saved harness runs:

```bash
python -m evals.compare before after
```

`freeze_dataset.py` builds a new dataset from your own `ideas.db`.
