"""Render the body of Table II from frozen Flash factorial results."""
import csv
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[2]
    with (root / "results/packet_1/summary.csv").open(newline="") as stream:
        cells = {(row["arm"], row["load"]): row for row in csv.DictReader(stream)
                 if row["stage"] == "1A"}
    lines = []
    for arm in ("R0", "T0", "S0", "R+", "T+", "S+", "H"):
        entries = [arm]
        for load in ("2K", "12K", "36K"):
            row = cells[arm, load]
            assert int(row["n"]) == 60
            entries.extend([f'{row["semantic"]}/{row["strict"]}',
                            f'{float(row["mean_e2e_tokens"]) / 1000:.2f}'])
        lines.append(" & ".join(entries) + r" \\")
    lines.append(r"\bottomrule")
    (root / "paper/cells.tex").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
