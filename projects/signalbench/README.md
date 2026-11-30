# SignalBench | Telemetry incident training on your PC

A CPU-first machine-learning portfolio project: generate reproducible telemetry, compare a latency-only alert against gradient boosting, and see exactly what a later traffic shift does to the evaluation. No private data, API keys, GPU, or subscriptions. Training is offline after dependency installation.

## Run on Windows

Use 64-bit Python 3.12 and PowerShell. Open PowerShell in the extracted `signalbench` folder; no activation script is necessary.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m signalbench --out results/quick.json
```

For a fair local CPU comparison, run the same workload three times with each thread limit while idle and compare median **fit** time; use the same Python, seed and profile. Fit timing is distinct from inference and full workflow latency. The thread limit controls model work, not overall CPU use. Start with 1 and 2, then try 4 if your machine is cool and idle.

```powershell
foreach ($threads in 1,2,4) {
    foreach ($run in 1..3) {
        .\.venv\Scripts\python.exe -m signalbench --profile workstation --threads $threads --seed 73 --out "results/workstation-${threads}t-${run}.json"
    }
}
```

Quick = 12,000 rows; workstation = 250,000 rows. Add `--events 1000000` only after the smaller run is comfortable. Do not compare these Windows results against the Linux cloud as if they were a controlled hardware benchmark.

## Evaluation

The model learns on the first 60% of events. Both alert thresholds are chosen on the next 20% using F1; the final 20% is scored after introducing a synthetic drift. The timestamp is only for splitting. Average precision evaluates rankings without the alert cutoff; precision, recall and F1 evaluate decisions at the chosen cutoff.

| Test run | Latency-only AP | Model AP | Latency-only F1 | Model F1 | Latency-only recall | Model recall |
|---|---:|---:|---:|---:|---:|---:|
| Quick, 12k events | 0.4708 | 0.7260 | 0.4877 | 0.6485 | 0.6863 | 0.6471 |
| Workstation, 250k events | 0.4536 | 0.7454 | 0.4983 | 0.6686 | 0.7219 | 0.6739 |

At the F1-selected cutoff, the model **misses more incidents**, even though it ranks cases better and improves F1; production alert selection would need an explicit missed-incident cost or minimum recall. These runs are on synthetic telemetry and are not evidence of production performance. See [model card](MODEL_CARD.md) and JSON plus test log in [evidence](evidence/).

## Turn it into a project you can own

1. Reproduce the quick run on Windows and record each command, Python version, and median fit time for your workstation runs.
2. Implement a recall-constrained threshold that minimizes false alarms while achieving at least 80% validation recall. Write a test that catches any use of test labels in cutoff selection; report test recall honestly if it falls below 80%.
3. Add a classifier limited to the same latency feature as the baseline. This separates the benefit of more signals from the benefit of a more flexible model. Predefine a new later holdout before tuning.
4. For a later paired dashboard milestone, display an alert's score and the current threshold, expose baseline versus model disagreement, and label all synthetic data. The v1 benchmark does not claim a live integration.

Interview prompt: Why choose chronological validation, and why can a model with higher average precision still miss more incidents at a chosen cutoff?

Technical reference: [scikit-learn average precision](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.average_precision_score.html).
