"""Render the four manuscript figures from frozen tables without fitting a model.

From any directory, run: python /path/to/analysis/packet_3_1/figures.py
Use --output DIRECTORY to regenerate the vector graphics in a separate directory.
"""
import argparse
import json
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
from matplotlib import font_manager, pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import NullLocator
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
LOADS = ["2K", "12K", "36K"]
ARMS = ["R0", "T0", "S0", "R+", "T+", "S+", "H"]
TINT = dict(zip(ARMS, ["#35485b", "#8b5319", "#795082", "#236585", "#985716", "#704b83", "#00675c"]))
MARK = dict(zip(ARMS, ["o", "s", "^", "D", "P", "v", "X"]))
GRID = "#dbdee1"
INK = "#252c31"
BLUE = "#215c80"
TEAL = "#00675c"
ORANGE = "#a1491d"
WIDTH = 7.02


def select_font():
    # Matplotlib includes STIXGeneral, so the supplement also works without
    # the system Times fonts used for the released figures.
    for name in ("Times New Roman", "TeX Gyre Termes", "Nimbus Roman", "STIXGeneral"):
        try:
            font_manager.findfont(name, fallback_to_default=False)
            return name
        except ValueError:
            continue
    raise RuntimeError("A Times-compatible font is required")


def write_figure(fig, output, name):
    fig.savefig(output / (name + ".pdf"), metadata={"CreationDate": None, "ModDate": None})
    fig.savefig(output / (name + ".svg"), metadata={"Date": None})
    plt.close(fig)


def axes_pair(height, bottom=.205, right=.984, gap=.27):
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, height))
    fig.subplots_adjust(left=.083, right=right, bottom=bottom, top=.89, wspace=gap)
    for ax in axes:
        ax.set_axisbelow(True)
        ax.grid(axis="y", color=GRID, linewidth=.45)
        ax.tick_params(length=2.5, width=.6, pad=2.1)
    return fig, axes


def title(ax, label):
    ax.set_title(label, loc="left", pad=4, weight="bold")


def mark_text(ax, label, x, y, offset=(3, 3), **kwargs):
    return ax.annotate(label, (x, y), xytext=offset, textcoords="offset points", **kwargs)


def main_factorial(output, main):
    fig, (left, right) = axes_pair(2.17, gap=.22)
    for arm in ARMS:
        rows = main[main.arm == arm].set_index("load").loc[LOADS]
        assert list(rows.n) == [60] * 3
        left.plot(LOADS, rows.semantic_pct, color=TINT[arm], marker=MARK[arm], label=arm,
                  linestyle="--" if arm.endswith("0") else "-", markersize=4.4,
                  markerfacecolor="white" if arm.endswith("0") else TINT[arm])
        row = rows.loc["36K"]
        x, y = row.mean_e2e_tokens / 1000, row.semantic_pct
        right.plot(x, y, marker=MARK[arm], color=TINT[arm], markersize=5, linestyle="none")
        offset = {"H": (-11, -11), "T+": (2, 4), "R+": (-8, 4), "S+": (-17, -11),
                  "S0": (3, 4), "T0": (3, 4), "R0": (3, 3)}[arm]
        mark_text(right, arm, x, y, offset)
    for ax in (left, right):
        ax.set(ylim=(-3, 112), yticks=[0, 25, 50, 75, 100])
    left.set(xlim=(-.11, 2.11), xlabel="Nominal observation size", ylabel="Semantic exact match (%)")
    left.legend(ncol=4, loc="center", bbox_to_anchor=(.55, .42), handlelength=1.45,
                columnspacing=.65, labelspacing=.35, handletextpad=.38)
    right.set_xscale("log")
    right.set_xlim(2.4, 135)
    right.set_xticks([3, 10, 30, 100], ["3", "10", "30", "100"])
    right.xaxis.set_minor_locator(NullLocator())
    right.set_xlabel("Mean E2E tokens (thousands, log scale)")
    title(left, "(a) Accuracy across observation sizes")
    title(right, "(b) Accuracy and cost at 36K")
    write_figure(fig, output, "main")


def contrast(df, name):
    return df[df.contrast == name].set_index("load").loc[LOADS]


def effect(ax, rows, limits, ticks):
    estimate = rows.difference_pp.to_numpy()
    ax.axhline(0, color="#55595a", lw=.7, ls=(0, (4, 3)))
    ax.errorbar(range(3), estimate, [estimate - rows.ci_low, rows.ci_high - estimate],
                fmt="o", color=BLUE, capsize=4, markersize=4)
    ax.set(xticks=range(3), xticklabels=LOADS, xlim=(-.45, 2.45), ylim=limits, yticks=ticks,
           ylabel="Paired difference (pp)", xlabel="Nominal observation size")


def bar_series(ax, labels, groups, keys, totals, colors):
    x = np.arange(len(labels))
    for i, key in enumerate(keys):
        counts = np.asarray(groups[i])
        bars = ax.bar(x + (i - .5) * .33, counts / totals * 100, width=.30,
                      facecolor=colors[i], edgecolor=INK, linewidth=.6,
                      hatch=["", "////"][i], label=key)
        ax.bar_label(bars, labels=[str(int(y)) for y in counts], fontsize=8.1, padding=1)
    ax.set(xticks=x, xticklabels=labels, ylim=(0, 113), yticks=[0, 25, 50, 75, 100],
           ylabel="Semantic exact match (%)")
    return ax.legend(ncol=2, bbox_to_anchor=(.5, -.15), loc="upper center", handlelength=1.2,
                     columnspacing=1.3, handletextpad=.4, borderaxespad=0)


def timing_and_boundary(output, c1, c2):
    fig, (left, right) = axes_pair(1.97, bottom=.24, gap=.33)
    keys = ["S0", "S+"]
    counts = []
    for arm in keys:
        row = contrast(c1, arm + " Early vs Late").loc["12K"]
        counts.append([row.second_correct, row.first_correct])
    bar_series(left, ["Late", "Early"], counts, keys, 30, ["#b6cbd5", "#57778a"])
    effect(right, contrast(c1, "Early-Late interaction S+ minus S0"), (-96, 5), [-90, -60, -30, 0])
    title(left, "(a) Summary timing at 12K")
    title(right, "(b) Timing gain with access minus without")
    write_figure(fig, output, "timing")

    fig, (left, right) = axes_pair(1.97, bottom=.24, gap=.33)
    sub = pd.read_csv(ROOT / "results/packet_1/subgroups.csv")
    keys = ["H", "T+"]
    counts = []
    for arm in keys:
        rows = sub.query("arm == @arm and stage == '1A' and load == '36K' and factor == 'type'")
        rows = rows.set_index("level").loc[["F", "J", "C"]]
        assert list(rows.n) == [20] * 3
        counts.append(rows.semantic)
    bar_series(left, ["Filter", "Join", "Exceptions"], counts, keys, 20, ["#67a59a", "#e0ba91"])
    effect(right, contrast(c2, "Model interaction H vs T+"), (-6, 24), [-5, 0, 5, 10, 15, 20])
    title(left, "(a) Evidence dependency at 36K")
    title(right, "(b) Change in H minus T+ from Flash to Pro")
    write_figure(fig, output, "boundary")


POLICIES = {
    "CSOP": (ORANGE, "o", "-", 4.1),
    "Load-only": (BLUE, "x", (0, (4, 2)), 5.5),
    "Train-static": (TEAL, "s", (0, (1, 2)), 7.3),
}


def policy_outcomes(ax, summary, penalties, illustrative):
    points = {}
    for name in ("Train-static", "Load-only", "CSOP"):
        series = summary[summary.method == name].set_index("penalty").loc[penalties]
        points[name] = np.column_stack([series.mean_tokens / 1000, 100 * series.correct / series.n])
        color, marker, line, size = POLICIES[name]
        ax.plot(*points[name].T, color=color, marker=marker, linestyle=line, markersize=size,
                markerfacecolor="none" if name == "Train-static" else color, label=name)

    # The two controls have the same outcome at the illustrative penalty.
    for point in np.unique([xy[penalties.index(illustrative)] for xy in points.values()], axis=0):
        ax.plot(*point, marker="o", markerfacecolor="none", markeredgecolor=INK,
                markersize=11, linestyle="none", markeredgewidth=.9, zorder=6)

    # Grouped text denotes truly coincident results, verified against the CSV.
    for name in ("Load-only", "Train-static"):
        assert np.all(points[name][:4] == points[name][0])
        assert np.array_equal(points[name][5], points[name][6])
    assert np.array_equal(points["Load-only"][0], points["Train-static"][0])
    assert all(((p[:, 0] >= 5.65) & (p[:, 0] <= 8.65) &
                (p[:, 1] >= 82.6) & (p[:, 1] <= 98.45)).all() for p in points.values())

    label_offsets = [(-10, -8), (-4, 5), (1, -10), (-9, 7), (-13, 5), (-15, 4), (4, -3)]
    for penalty, (x, y), offset in zip(penalties, points["CSOP"], label_offsets):
        mark_text(ax, f"{penalty:g}".lstrip("0") or "0", x, y, offset, color=ORANGE, fontsize=7.6)
    for name, index, text, offset in [
        ("Load-only", 0, "0–.02", (7, 3)),
        ("Load-only", 4, ".04", (4, -2)),
        ("Load-only", 6, ".08, .16", (0, 6)),
        ("Train-static", 4, ".04", (5, -2)),
        ("Train-static", 6, ".08, .16", (-6, 5)),
    ]:
        x, y = points[name][index]
        mark_text(ax, text, x, y, offset, color=INK, fontsize=7.6,
                  ha="right" if offset[0] < 0 else "left")
    ax.set(xlim=(5.65, 8.65), ylim=(82.6, 98.45), xticks=[6, 6.5, 7, 7.5, 8, 8.5],
           yticks=[84, 88, 92, 96], xlabel="Mean standalone E2E tokens (thousands)",
           ylabel="Semantic exact match (%)")
    title(ax, "(a) Held-out accuracy and cost")
    handles, names = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], names[::-1], ncol=3, loc="upper center", bbox_to_anchor=(.50, -.22),
              handlelength=1.6, handletextpad=.32, columnspacing=.80, borderaxespad=0)


def utility_differences(ax, intervals, penalties, illustrative):
    controls = ["Load-only", "Train-static", "Always T+"]
    styles = {"Load-only": (BLUE, "x"), "Train-static": (TEAL, "s"),
              "Always T+": ("#704b83", "^"), "All three": (INK, "o")}
    grid = intervals[intervals.control.isin(controls)].set_index(["penalty", "control"])
    assert grid.index.is_unique and len(grid) == len(penalties) * len(controls)
    assert grid.low.min() >= -.085 and grid.high.max() <= .305

    ax.grid(False)
    ax.grid(axis="x", color=GRID, linewidth=.45)
    mid = penalties.index(illustrative)
    ax.axhspan(mid - .43, mid + .43, color="#edf0f0", zorder=0)
    ax.axvline(0, color="#63686c", linewidth=.75, linestyle=(0, (3, 2)))

    for i, penalty in enumerate(penalties):
        data = grid.loc[penalty, :].loc[controls]
        same = len(data[["delta", "low", "high"]].drop_duplicates()) == 1
        for name, y, row in ([("All three", i, data.iloc[0])] if same else
                             [(c, i + dy, data.loc[c]) for c, dy in zip(controls, (-.25, 0, .25))]):
            color, marker = styles[name]
            ax.errorbar(row.delta, y, xerr=[[row.delta - row.low], [row.high - row.delta]],
                        fmt=marker, markersize=3.8, color=color, capsize=1.65,
                        markerfacecolor="white" if name == "Train-static" else color,
                        elinewidth=.9, capthick=.7, markeredgewidth=.85, zorder=3)
    ax.set(ylim=(len(penalties) - .52, -.52), yticks=range(len(penalties)),
           yticklabels=[f"{p:g}" for p in penalties], ylabel="Penalty λ",
           xlim=(-.085, .305), xticks=[-.05, 0, .10, .20, .30],
           xticklabels=["−.05", "0", ".10", ".20", ".30"], xlabel="Mean utility difference (CSOP − control)")
    ax.get_yticklabels()[mid].set_weight("bold")
    title(ax, "(b) Paired utility differences")
    handles = [Line2D([], [], color=color, marker=marker, markersize=3.8, linewidth=.85,
                      markerfacecolor="white" if name == "Train-static" else color, label=name)
               for name, (color, marker) in styles.items()]
    ax.legend(handles=handles, ncol=2, loc="upper center", bbox_to_anchor=(.50, -.22),
              columnspacing=1.4, labelspacing=.12, handlelength=1.45, handletextpad=.4,
              borderaxespad=0)


def policy_figure(output):
    folder = ROOT / "analysis/packet_3/m1"
    spec = json.loads((folder / "spec.json").read_text())
    summary = pd.read_csv(folder / "summary.csv").query("split == 'family'")
    intervals = pd.read_csv(folder / "utility_intervals.csv").query("split == 'family' and metric == 'utility'")
    assert summary.n.eq(180).all()
    fig, (left, right) = axes_pair(2.75, bottom=.30, right=.989, gap=.35)
    policy_outcomes(left, summary, spec["lambdas"], spec["illustrative_lambda"])
    utility_differences(right, intervals, spec["lambdas"], spec["illustrative_lambda"])
    write_figure(fig, output, "policy")


def render(output):
    output.mkdir(parents=True, exist_ok=True)
    style = {"font.family": select_font(), "font.size": 8.5, "axes.titlesize": 9.1,
             "axes.labelsize": 8.7, "axes.labelpad": 2.1, "xtick.labelsize": 8.2,
             "ytick.labelsize": 8.2, "legend.fontsize": 8.2, "legend.frameon": False,
             "legend.borderpad": .15, "axes.spines.top": False, "axes.spines.right": False,
             "axes.linewidth": .65, "lines.linewidth": 1.1, "text.color": INK,
             "pdf.fonttype": 42, "svg.fonttype": "none", "svg.hashsalt": "qtm-final-polish"}
    with plt.rc_context(style):
        main = pd.read_csv(ROOT / "results/packet_1/summary.csv").query("stage == '1A'")
        main_factorial(output, main)
        timing_and_boundary(output, pd.read_csv(ROOT / "results/packet_1/contrasts.csv"),
                            pd.read_csv(ROOT / "results/packet_2/contrasts.csv"))
        policy_figure(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "paper/figures")
    render(parser.parse_args().output)
