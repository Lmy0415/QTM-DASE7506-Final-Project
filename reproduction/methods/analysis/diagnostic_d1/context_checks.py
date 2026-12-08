"""Describe evidence annotations and predicate selectivity on the locked snapshots."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'reports/diagnostic_d1'


def records(name):
    with (ROOT / name).open() as stream:
        return [json.loads(line) for line in stream]


def eligible_keys(spec, tables):
    primary, dimension, group, _ = spec['names']
    if spec['route'] == 'direct':
        return {spec['anchor']}, None, None
    if spec['route'] == 'name':
        return {row[spec['fk']] for row in tables[dimension]
                if row[spec['label']] == spec['anchor']}, None, None
    if spec['route'] == 'group':
        groups = {r[spec['group']] for r in tables[group]
                  if r[spec['group_label']] == spec['anchor']}
        matched = [r for r in tables[dimension] if r[spec['group']] in groups]
        with_facet = [r for r in matched if r[spec['facet']] == spec['facet_value']]
        return {r[spec['fk']] for r in with_facet}, len(matched), len(with_facet)
    raise ValueError(f"Unknown route {spec['route']}")


def main():
    specs = {r['base']: r for r in records('private/formal/task_spec.jsonl')}
    oracle = {r['instance']: r for r in records('private/formal/oracles.jsonl')}
    rows = []
    for inst, check in sorted(oracle.items()):
        spec = specs[check['base']]
        tables = {h['table']: h['rows'] for h in json.loads(
            (ROOT / 'state/formal_snapshots' / (inst + '.json')).read_text())}
        facts = tables[spec['names'][0]]
        keys, group_count, facet_count = eligible_keys(spec, tables)
        candidates = [r for r in facts if r[spec['fk']] in keys]
        within = sum(spec['lo'] <= r[spec['x']] <= spec['hi'] for r in candidates)
        flags = check['table_removal']['individual_deletion_changes']
        protected = [key for values in spec['protected_hashes'].values() for key in values]
        assert set(flags) == set(protected) and len(flags) == len(protected)
        assert all(type(x) is bool for x in flags.values())
        rows.append(dict(instance=inst, base=spec['base'], load=inst.split('-')[-1],
                         domain=spec['domain'], dependency=spec['kind'], metric=spec['metric'],
                         protected_rows=len(flags), individually_changes_oracle=sum(flags.values()),
                         individually_same_oracle=len(flags)-sum(flags.values()),
                         fact_rows_with_resolved_keys=len(candidates), after_numeric_interval=within,
                         dimension_rows_in_group=group_count, after_dimension_facet=facet_count))
    with (OUT / 'context_annotation_limits.csv').open('w', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    large = [r for r in rows if r['load'] == '36K']
    grouped = [r for r in rows if r['dimension_rows_in_group'] is not None]
    result = {
        'instances':len(rows), 'unique_bases':len(specs),
        'interval_redundant_given_keys':sum(r['fact_rows_with_resolved_keys'] == r['after_numeric_interval'] for r in rows),
        'group_route_instances':len(grouped),
        'facet_redundant_given_group':sum(r['dimension_rows_in_group'] == r['after_dimension_facet'] for r in grouped),
        'protected_rows_36K':sum(r['protected_rows'] for r in large),
        'individually_changes_oracle_36K':sum(r['individually_changes_oracle'] for r in large),
        'bases_with_a_protected_row_not_individually_changing_oracle_36K':sum(r['individually_same_oracle'] > 0 for r in large),
    }
    (OUT / 'context_annotation_limits.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
