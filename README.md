<img src="https://img.shields.io/badge/LogSight-Multi--View%20Log%20Anomaly%20Detection%20on%20BGL-F6EBCB?style=for-the-badge&labelColor=7F011F&logo=data%3Aimage%2Fsvg%2Bxml%3Bbase64%2CPHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAzMiAzMiI%2BPHBhdGggZmlsbD0iI0Y2RUJDQiIgZD0iTTYgN2gzdjE4SDZ6bTUgMGgxLjV2MThIMTF6bTQgMGg0djE4aC00em02IDBoMS41djE4SDIxem0zLjUgMEgyNnYxOGgtMS41eiIvPjwvc3ZnPg%3D%3D" width="100%">

<h1 align="center">LogSight: An Evaluation of Multi-View Unsupervised Log Anomaly Detection on BGL</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10-7F011F?style=flat-square&labelColor=2A1514&logo=python&logoColor=F6EBCB" alt="Python: 3.10">
  <img src="https://img.shields.io/badge/FastAPI-backend-7F011F?style=flat-square&labelColor=2A1514&logo=fastapi&logoColor=F6EBCB" alt="FastAPI: backend">
  <img src="https://img.shields.io/badge/React-19-7F011F?style=flat-square&labelColor=2A1514&logo=react&logoColor=F6EBCB" alt="React: 19">
  <img src="https://img.shields.io/badge/scikit--learn-1.7-7F011F?style=flat-square&labelColor=2A1514&logo=scikitlearn&logoColor=F6EBCB" alt="scikit-learn: 1.7">
  <img src="https://img.shields.io/badge/Sentence--BERT-MiniLM--L6--v2-7F011F?style=flat-square&labelColor=2A1514&logo=huggingface&logoColor=F6EBCB" alt="Sentence-BERT: MiniLM-L6-v2">
  <img src="https://img.shields.io/badge/SQLite-storage-7F011F?style=flat-square&labelColor=2A1514&logo=sqlite&logoColor=F6EBCB" alt="SQLite: storage">
  <img src="https://img.shields.io/badge/Dataset-BGL-7F011F?style=flat-square&labelColor=2A1514" alt="Dataset: BGL">
  <img src="https://img.shields.io/badge/Learning-unsupervised-7F011F?style=flat-square&labelColor=2A1514" alt="Learning: unsupervised">
  <img src="https://img.shields.io/badge/App%20tests-32%20passed-7F011F?style=flat-square&labelColor=2A1514&logo=pytest&logoColor=F6EBCB" alt="App tests: 32 passed">
  <img src="https://img.shields.io/badge/Research%20tests-60%20passed,%204%20skipped-7F011F?style=flat-square&labelColor=2A1514&logo=pytest&logoColor=F6EBCB" alt="Research tests: 60 passed, 4 skipped">
</p>

## 📖 About

LogSight is a web application and research pipeline for **BlueGene/L (BGL)** supercomputer logs.

📤 Upload a log ➜ 🚩 flag unusual lines ➜ 💡 explain why ➜ 🧩 group into incidents ➜ 🔍 rank likely origins

- 🤔 **Why we built it:** large systems write millions of log lines, and real failures hide among them.
  Labelled failures are rare, and fixed rules only catch problems someone expected.
- 🎯 **What we asked:** can looking at each line from three sides, without labels, find them?
- ⚠️ **What we found:** not well enough. A simple log-level rule does far better.
  So this project is an honest evaluation, with a working tool for inspecting logs.

## ⚙️ How it works

<p align="center">
  <img src="application/docs/System%20Architecture%204.png" alt="LogSight architecture" width="100%">
</p>

LogSight learns from the first 60% of a log, then checks every line three ways:

| View | Question | Detector |
|---|---|---|
| 🧠 Semantic | Is the message text unusual? | Sentence-BERT (`all-MiniLM-L6-v2`) and KMeans prototypes |
| 🧱 Structural | Is the line's shape unusual? | Isolation Forest and Local Outlier Factor |
| ⏱️ Temporal | Is the timing or order unusual? | Hidden Markov Model and rolling z-score |

1. ⚖️ **Combine:** the three scores are blended with per-line reliability weights.
2. 🚩 **Flag:** a rolling median + MAD cutoff picks unusual lines and gives each a severity.
3. 🧩 **Group:** flags less than 10 minutes apart form one incident.
4. 🔍 **Rank:** components are ranked as possible origins: appeared first 35%, severity 30%, frequency 20%, co-occurrence 15%.

## 📊 Results on full BGL

> ❌ **The combined LogSight score does not work well on this data.** 🏆 A simple log-level rule is far stronger.

4,713,483 lines, split by time: 60% learning, 20% validation, 20% test (942,697 lines, 4.9% anomalies).
Cutoffs were chosen on validation labels only. The detector never reads labels.

| Method (test split) | AUC-ROC | AUC-PR | Precision | Recall | F1 |
|---|---|---|---|---|---|
| ❌ **LogSight (combined)** | **0.373** | **0.056** | 0.075 | 0.077 | 0.076 |
| LogSight, app default cutoff | 0.373 | 0.056 | 0.069 | 0.135 | 0.092 |
| Semantic view only | 0.333 | 0.082 | 0.183 | 0.086 | 0.117 |
| Structural view only | 0.828 | 0.591 | 0.267 | 0.372 | 0.311 |
| Temporal view only | 0.509 | 0.050 | 0.140 | 0.065 | 0.089 |
| Baseline: rare template | 0.584 | 0.058 | 0.060 | 0.978 | 0.113 |
| 🏆 Baseline: log level | 0.977 | 0.528 | 0.519 | 1.000 | 0.683 |

- AUC-ROC 0.5 is random ranking. The combined score is below it on test, and 0.610 on validation.
- The structural view scored 0.828 on test but 0.430 on validation. Choosing it from the test result would be selection on test.
- Why the combination fails has not been analysed yet.
- Earlier versions of the project had already inspected this test period, so this is not a fully blind test.

Saved evidence: [`research/results/tables/bgl/`](research/results/tables/bgl/) and
[`research/results/runs/`](research/results/runs/) (locked settings and run record).

## 🔁 Phase I and Phase II

| | AUC-ROC | AUC-PR | F1 | How it was measured |
|---|---|---|---|---|
| Phase I | 0.7237 | 0.1900 | 0.108 | One embedding per template; view multipliers and cutoff chosen from test results |
| Phase II (current) | 0.373 | 0.056 | 0.076 | One embedding per line; label-free weighting; cutoffs chosen on validation; baselines added |

Phase II scores are **lower**. The improvement is in how the system is evaluated, not in the score.
The two rows are not directly comparable, and Phase I figures must not be quoted as current performance.

## 🖥️ Application

Upload a raw BGL log. The pipeline runs in the background and the dashboard shows an overview,
time and component breakdown, incidents, the three views, flagged lines with explanations, templates,
and a printable report with JSON download. Treat flags as lines to inspect, not as confirmed faults.

On demo sample 1 (50,000 lines): 194 templates, 9,002 flagged lines, 96 incidents.
The application and research engines are identical copies, and a score-parity check on this sample gives a difference of 0.0.

Uploads that are empty, over the size limit, not BGL format, or under 100 valid lines are rejected with a message.

## ▶️ Run it

<details>
<summary><b>Click for setup, test and research commands</b></summary>
<br>

Requires Python 3.10. Node.js 22 only to rebuild the dashboard. The first run downloads the embedding model.

**Application** (Windows: double-click `application\run.bat`):

```bash
cd application && ./run.sh          # http://127.0.0.1:8000, API docs at /docs
```

Upload a log from `application/samples/`.

**Tests**

```bash
cd application && .venv/Scripts/python -m pytest backend/tests
cd research    && .venv/Scripts/python -m pytest tests
```

**Research** (from `research/`, needs `data/raw/bgl/BGL.log`, which is not in Git):

```bash
research.bat logsight --stage score      # about 35 minutes on a 16 GB CPU-only laptop
research.bat logsight --stage evaluate   # selects on validation, then evaluates test
python scripts/run_record.py             # data fingerprint and package versions
research.bat parity                      # app and research score parity
```

</details>

## 📂 Layout

<details>
<summary><b>Click for the folder layout</b></summary>
<br>

| Folder | Contents |
|---|---|
| `application/` | `engine/` (pipeline), `backend/` (FastAPI, SQLite), `frontend/` (React), `samples/`, `docs/` |
| `research/` | `logsight_run.py` (final method), `logsight_engine/` (copy of the app engine), `evaluation/`, `results/`, `docs/` |

`research/bgl_prep/` and `research/run_pipeline.py` are retired and kept for history.
The report, paper and SRS describe these results.

</details>

## 🚧 Limitations

- BGL format only. Batch only, no streaming.
- Unsupervised, and weak on the full test split (see above).
- Parser accuracy is not measured: there is no template ground truth.
- Drain3 templates and severity levels use the whole uploaded batch.
- Severity is relative to the other flagged lines in the same run.
- Root-cause candidates are correlation-based guesses, not causal proof. They are not evaluated against ground truth.
- Thunderbird is not supported.

## 🙌 Team

**Jegadeeswaran D**, **Karthick S**, **Koushal V**

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:F6EBCB,100:7F011F&height=140&section=footer" width="100%"/>

<br/>

<i>✨ Learn what normal looks like, flag what doesn't, explain why, and point to where it started. ✨</i>

</div>
