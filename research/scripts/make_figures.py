"""Draw the three result charts from the saved final tables (no scores or labels are re-read).

    python scripts/make_figures.py      # writes results/figures/v2_*.png
"""
from pathlib import Path

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parents[1]
TAB, FIG = HERE / "results/tables/bgl", HERE / "results/figures"
BLUE, GREY, RED = "#1f4e79", "#a6a6a6", "#a23b2a"
plt.rcParams.update({"font.family": "Times New Roman", "font.size": 9, "axes.spines.top": False,
                     "axes.spines.right": False, "savefig.dpi": 300})


def finish(fig, ax, name: str) -> None:
    ax.axhline(0.5, color="black", linewidth=0.8, linestyle="--")
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("AUC-ROC")
    fig.tight_layout()
    fig.savefig(FIG / name)
    plt.close(fig)


def labelled(ax, bars) -> None:
    ax.bar_label(bars, fmt="%.2f", padding=1, fontsize=8)


def main() -> None:
    main_t = pd.read_csv(TAB / "main_results_v2.csv")
    sub = pd.read_csv(TAB / "seen_unseen_v2.csv")
    main_t = main_t[main_t.operating_point != "app_default"]
    auc = main_t.set_index(["method", "split"]).roc_auc
    names = {"logsight": "LogSight", "semantic": "Semantic", "structural": "Structural",
             "temporal": "Temporal", "rare_template": "Rare\nmessage", "log_level": "Log\nlevel"}

    fig, ax = plt.subplots(figsize=(3.5, 2.4))
    labelled(ax, ax.bar(list(names.values()), [auc[(m, "test")] for m in names],
                        color=[RED, BLUE, BLUE, BLUE, GREY, GREY]))
    ax.tick_params(axis="x", labelsize=7)
    finish(fig, ax, "v2_methods_test.png")

    views = ["semantic", "structural", "temporal", "logsight"]
    fig, ax = plt.subplots(figsize=(3.5, 2.4))
    for offset, split, color in ((-0.2, "validation", GREY), (0.2, "test", BLUE)):
        labelled(ax, ax.bar([i + offset for i in range(4)], [auc[(m, split)] for m in views], 0.4,
                            label=split.title(), color=color))
    ax.set_xticks(range(4), [names[m] for m in views])
    ax.legend(frameon=False, ncol=2, loc="upper left")
    finish(fig, ax, "v2_validation_test.png")

    s = sub[(sub.method == "logsight") & (sub.operating_point == "val_tuned")].set_index(["split", "template_group"])
    fig, ax = plt.subplots(figsize=(3.5, 2.4))
    for offset, group, color in ((-0.2, "seen", GREY), (0.2, "unseen", BLUE)):
        labelled(ax, ax.bar([i + offset for i in range(2)], [s.roc_auc[(p, group)] for p in ("validation", "test")],
                            0.4, label=f"{group.title()} templates", color=color))
    ax.set_xticks(range(2), ["Validation", "Test"])
    ax.legend(frameon=False, ncol=2, loc="upper left")
    finish(fig, ax, "v2_seen_unseen.png")


if __name__ == "__main__":
    main()
