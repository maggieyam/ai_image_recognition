# Designing an eval

Use an eval when **the result depends on how good a model's output is**. For example: transcription accuracy, what Qwen writes, the moods it picks. Also for repeated speed or memory measurements.

A pass-or-fail test checks the code around a model. An eval checks the output. A model feature usually needs both.

`design-end-to-end-tests` and `design-code` only **design** evals. The implementation step builds and runs them.

## Lessons from the removed feelings eval

Commit `0511e63` removed the first eval. It measured the existing face model, not the PR's work. It scored by keyword. Its labels were rough. It had no hard cases.

So every eval must:

| Rule | Example |
|---|---|
| Measure this work's choices | With and without the change, or against a target |
| Use a score that fits | Word error rate, CLIP similarity, a rating against a short rubric. Not keyword counts |
| Say who labels, and how labels are checked | Two people label 20 examples and compare |
| Include hard cases, reported apart | Several people, noise, faces turned away |
| Check any AI judge against people first | On some of the examples |

## Data

- Examples, labels and outputs stay in `data/`. Never commit them.
- The script can be committed.
- Issues show overall scores only.
- Check the licence before sending data to an outside service.

## Template

```markdown
**<E or T number> · Eval: <what it measures>**
- **Question:** <what it checks about this work>
- **Compared with:** <without the change, or a target>
- **Examples:** <how many, from where, licence, where in data/, hard cases, who labels>
- **Score:** <how each result is scored>
- **Runs:** <settings, repeats, machine>
- **Passes when:** <target or comparison>
- **Cost:** <time, GPU, downloads, people's time>
```

Leave out lines that don't apply.
