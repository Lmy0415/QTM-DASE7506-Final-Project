"""Tabulate both members of each H/T+ pair by exact initial record visibility."""
import csv
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / 'reports/diagnostic_d1'


def main():
    with (OUT / 'coverage_instances.csv').open() as f:
        by_base = defaultdict(dict)
        for r in csv.DictReader(f):
            if r['load'] == '36K' and r['representation'] in ('H','T'):
                by_base[r['base']][r['representation']] = r
    groups = defaultdict(Counter)
    for base, pair in by_base.items():
        h, t = pair['H'], pair['T']
        h_ok, t_ok = int(h['semantic_on']), int(t['semantic_on'])
        outcome = {(1,1):'both_correct',(1,0):'H_only',(0,1):'Tplus_only',(0,0):'both_wrong'}[h_ok,t_ok]
        for cohort in ('all',h['type']):
            groups[cohort,'all_protected', h['coverage_class'], t['coverage_class']][outcome] += 1
        if h['type'] == 'C':
            labels = ['some' if int(r['revision_covered']) else 'zero' for r in (h,t)]
            groups['C','protected_revision',*labels][outcome] += 1
    assert len(by_base) == 60
    cols = ['dependency','annotation','H_visibility','Tplus_visibility','n','both_correct','H_only','Tplus_only','both_wrong']
    with (OUT / 'visibility_pairs.csv').open('w', newline='') as out:
        table = csv.writer(out)
        table.writerow(cols)
        for group, counts in sorted(groups.items()):
            table.writerow([*group,sum(counts.values()),*(counts[col] for col in cols[5:])])


if __name__ == '__main__':
    main()
