# Scoring Algorithm — Experimental Validation

## Objective

Evaluate how different group satisfaction and fairness weights affect the selection of activities in Group Trip Planner.

We compared three configurations:

- 90% group satisfaction / 10% fairness
- 60% group satisfaction / 40% fairness
- 20% group satisfaction / 80% fairness

## Experiment 1 — Conflicting Preferences

Three travellers with different interests.

| Metric | 90/10 | 60/40 | 20/80 |
|---|---|---|---|
| Average satisfaction | 55.5% | 55.5% | 54.5% |
| Minimum satisfaction | 43.3% | 43.3% | 46.7% |
| Satisfaction gap | 20.0 pp | 20.0 pp | 13.3 pp |

Increasing fairness reduced the satisfaction gap, with a small decrease in average satisfaction.

## Experiment 2 — Majority vs Minority

Three travellers with similar interests and one traveller with opposing preferences.

| Metric | 90/10 | 60/40 | 20/80 |
|---|---|---|---|
| Average satisfaction | 60.8% | 47.5% | 47.5% |
| Minimum satisfaction | 17.5% | 47.5% | 47.5% |
| Satisfaction gap | 60.0 pp | 0.0 pp | 0.0 pp |

The 60/40 configuration substantially improved the minority traveller's satisfaction compared with 90/10.

## Experiment 3 — Budget and Free-Text Preferences

Three travellers with different budgets and `must/avoid` preferences.

| Metric | 90/10 | 60/40 | 20/80 |
|---|---|---|---|
| Average satisfaction | 59.5% | 64.4% | 64.5% |
| Minimum satisfaction | 50.0% | 53.3% | 56.7% |
| Satisfaction gap | 16.7 pp | 20.0 pp | 20.0 pp |

The 20/80 configuration achieved the highest average and minimum satisfaction in this scenario.

## Functional Validation

**Budget sensitivity:** For the tested expensive activity, scores were 60% (low budget), 85% (medium budget), and 100% (high budget).

**Free-text preferences:** A museum received a baseline score of 0.5, increasing to 0.7 with `must=["museum"]` and decreasing to 0.2 with `avoid=["museum"]`.

All 10 existing scoring unit tests passed.

## Recommendation

Retain the original 60/40 configuration as a reasonable starting point. It offers meaningful minority protection without assigning an extreme weight to fairness.

These experiments demonstrate the trade-off between average group satisfaction and fairness, but do not establish a universally optimal configuration. Additional testing with more diverse groups would strengthen the recommendation.

## Running the Experiments

From the project root:

```bash
python3 -m scoring.experiment1_weights
python3 -m scoring.experiment2_minority
python3 -m scoring.experiment3_budget
python3 -m pytest scoring/tests/test_score.py -v
```