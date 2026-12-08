"""Redraw the final policy figure from the frozen family-held-out results."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from analysis.packet_3_1 import figures as previous

import numpy as np
import pandas as pd
from matplotlib import pyplot as plt
from matplotlib.container import ErrorbarContainer


def plot_outcomes(ax, summary, penalties, illustrative):
    coordinates = {}
    for name in ("Train-static", "Load-only", "CSOP"):
        series = summary.loc[summary.method == name].set_index("penalty").loc[penalties]
        xy = np.column_stack([series.mean_tokens / 1000, 100 * series.correct / series.n])
        color, marker, linestyle, size = previous.POLICIES[name]
        artist, = ax.plot(*xy.T, color=color, marker=marker, linestyle=linestyle,
                          markersize=size, markerfacecolor="none" if name == "Train-static" else color,
                          label=name)
        np.testing.assert_array_equal(artist.get_xydata(), xy)
        coordinates[name] = xy

    at_illustrative = np.unique([xy[penalties.index(illustrative)]
                                 for xy in coordinates.values()], axis=0)
    for x, y in at_illustrative:
        ax.plot(x, y, marker="o", markerfacecolor="none", markeredgecolor=previous.INK,
                markersize=11, linestyle="none", markeredgewidth=.9, zorder=6)

    for name in ("Load-only", "Train-static"):
        xy = coordinates[name]
        assert np.all(xy[:4] == xy[0]) and np.array_equal(xy[-2], xy[-1])
    assert np.array_equal(coordinates["Load-only"][0], coordinates["Train-static"][0])
    # All seven observations per method remain on the curve in the original order.
    # Label a few landmarks and the common control endpoint once.
    labels = [
        ("CSOP", 0., "0", (-9, -9)), ("CSOP", .02, ".02", (-8, 7)),
        ("CSOP", .04, ".04", (-13, 5)), ("CSOP", .16, ".16", (4, -3)),
        ("Load-only", 0., "0–.02", (6, 5)),
        ("Load-only", .04, ".04", (4, -3)), ("Train-static", .04, ".04", (5, -2)),
    ]
    for name, penalty, label, offset in labels:
        xy = coordinates[name][penalties.index(penalty)]
        color = previous.POLICIES[name][0] if name == "CSOP" else previous.INK
        previous.mark_text(ax, label, *xy, offset, color=color, fontsize=7.6)
    ax.set(xlim=(5.65, 8.65), ylim=(82.6, 98.45), xticks=[6, 6.5, 7, 7.5, 8, 8.5],
           yticks=[84, 88, 92, 96], xlabel="Mean standalone E2E tokens (thousands)",
           ylabel="Semantic exact match (%)")
    previous.title(ax, "(a) Held-out accuracy and cost")
    handles, names = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], names[::-1], ncol=3, loc="upper center", bbox_to_anchor=(.50, -.22),
              handlelength=1.6, handletextpad=.32, columnspacing=.8, borderaxespad=0)
    for xy in coordinates.values():
        assert (xy[:, 0] >= ax.get_xlim()[0]).all() and (xy[:, 0] <= ax.get_xlim()[1]).all()
        assert (xy[:, 1] >= ax.get_ylim()[0]).all() and (xy[:, 1] <= ax.get_ylim()[1]).all()
    return coordinates, len(labels), len(at_illustrative)


def verify_intervals(ax, intervals, penalties):
    controls = ("Load-only", "Train-static", "Always T+")
    table = intervals.loc[intervals.control.isin(controls)].set_index(["penalty", "control"])
    assert table.index.is_unique and len(table) == 3 * len(penalties)
    containers = [c for c in ax.containers if isinstance(c, ErrorbarContainer)]
    observed = {}
    for c in containers:
        mark, _, horizontal = c.lines
        x, y = mark.get_xydata()[0]
        left, right = horizontal[0].get_segments()[0][:, 0]
        observed[float(y)] = (float(x), float(left), float(right))
    expected_positions = set()
    for idx, penalty in enumerate(penalties):
        group = table.loc[penalty, :].loc[list(controls)]
        shared = len(group[["delta", "low", "high"]].drop_duplicates()) == 1
        for name, offset in zip(controls, (-.25, 0., .25)):
            y = idx if shared else idx + offset
            expected_positions.add(y)
            np.testing.assert_allclose(observed[y], group.loc[name, ["delta", "low", "high"]].to_numpy(dtype=float),
                                       rtol=0., atol=1e-15)
            assert ax.get_xlim()[0] <= observed[y][1] <= observed[y][2] <= ax.get_xlim()[1]
    assert set(observed) == expected_positions
    return len(table), len(observed)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--output", type=Path, required=True, help="Directory for policy.pdf and policy.svg")
    args.add_argument("--audit", type=Path, help="Optional path for the drawing verification JSON")
    options = args.parse_args()
    options.output.mkdir(parents=True, exist_ok=True)
    source = ROOT / "analysis/packet_3/m1"
    spec = json.loads((source / "spec.json").read_text())
    summary = pd.read_csv(source / "summary.csv").query("split == 'family'")
    intervals = pd.read_csv(source / "utility_intervals.csv").query("split == 'family' and metric == 'utility'")
    assert summary.n.eq(180).all()
    penalties, illustrative = spec["lambdas"], spec["illustrative_lambda"]
    font = previous.select_font()
    style = {"font.family": font, "font.size": 8.5, "axes.titlesize": 9.1, "axes.labelsize": 8.7,
             "axes.labelpad": 2.1, "xtick.labelsize": 8.2, "ytick.labelsize": 8.2, "legend.fontsize": 8.2,
             "legend.frameon": False, "legend.borderpad": .15, "axes.spines.top": False,
             "axes.spines.right": False, "axes.linewidth": .65, "lines.linewidth": 1.1,
             "text.color": previous.INK, "pdf.fonttype": 42, "svg.fonttype": "none",
             "svg.hashsalt": "qtm-final-polish"}
    with plt.rc_context(style):
        fig, (left, right) = previous.axes_pair(2.75, bottom=.30, right=.989, gap=.35)
        coords, nlabels, nrings = plot_outcomes(left, summary, penalties, illustrative)
        previous.utility_differences(right, intervals, penalties, illustrative)
        ncontrasts, npositions = verify_intervals(right, intervals, penalties)
        previous.write_figure(fig, options.output, "policy")

    if options.audit:
        data = {"input_sha256":{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in (source/"spec.json", source/"summary.csv", source/"utility_intervals.csv",
                                          ROOT/"analysis/packet_3_1/figures.py")},
                "font":font, "penalties":penalties, "illustrative_penalty":illustrative,
                "xy_semantic_accuracy_percent_vs_thousand_tokens":{
                    name:[{"mean_thousand_tokens":x, "semantic_percent":y} for x,y in xy]
                    for name,xy in coords.items()},
                "panel_a_labels":nlabels, "panel_a_rings":nrings, "panel_b_contrasts":ncontrasts,
                "distinct_interval_glyphs":npositions, "interval_endpoint_tolerance":1e-15,
                "generated_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
                                    (options.output/"policy.pdf",options.output/"policy.svg")}}
        options.audit.write_text(json.dumps(data,indent=2)+"\n")


if __name__ == "__main__":
    main()
