# LogSight — Research

Full-BGL experiment: pipeline run, label-based evaluation, notebooks, figures, reports.
Self-contained; every command runs from this folder. BGL labels are read only in `evaluation/`.

## Commands

Windows `research.bat <cmd>`, Linux/macOS `./research.sh <cmd>`:

| Command | Does |
|---|---|
| `setup` | Create `.venv` (Python 3.10), install `requirements.txt` |
| `pipeline` | Run all stages on `data/raw/bgl/BGL.log` (`--list`, `--from`, `--only`) |
| `logsight` | v2 engine (same logic as the app): `--dataset bgl --stage score\|evaluate\|all`; writes `results/runs/<dataset>_frozen_config.json` |
| `parity` | App vs research score parity on a 50k sample (needs torch) |
| `notebooks` | JupyterLab on `notebooks/` |

Run the evaluation after the pipeline: `python -m evaluation.run_bgl_evaluation`.
Tests: `python -m pytest tests`.

## Layout

```
run_pipeline.py   stage runner (bgl_prep/ only)
bgl_prep/         pipeline stages: ingest, parse, structural, semantic, temporal, fusion
evaluation/       label-based metrics and error analysis
notebooks/        01-02 EDA, 03-08 one per pipeline phase
scripts/          make_bgl_samples.py (cuts the 5 demo logs)
tests/            pytest suite
data/raw/<dataset>/  raw logs (local only)
data/samples/<dataset>/  demo samples
data/processed/   stage outputs (local only)
results/          figures/ and tables/ written by the pipeline
docs/             reports and papers
```

## Notes

- A full run takes hours and several GB of RAM; `BGL.log` and `data/processed/` are not in git.
- Old v1 numbers (AUC-ROC 0.7237) come from the retired `engine/` pipeline, not this one.
