"""Replay the pre-outcome extension feasibility checks from the public snapshot archive."""
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from reproduce import read, restore, require


def main():
    expected = json.loads(Path(__file__).with_name('feasibility.json').read_text())
    with tempfile.TemporaryDirectory() as folder:
        workspace = restore(Path(folder).resolve())
        sys.path.insert(0, str(workspace))
        from formal.truth import reference
        from qtm.common import encode, sha
        from qtm.tokens import tokens
        from qtm_v2.feedback import initial
        from reproduction.extension.interface import metadata, preview
        from reproduction.extension.reference_paths import selection, solve

        families = json.loads((workspace/'results/packet_1/diagnostic_ids.json').read_text())
        specs = {r['base']: r for r in read(workspace/'private/formal/task_spec.jsonl')}
        gold = {r['instance']: r['value'] for r in read(workspace/'private/formal/oracles.jsonl')}
        reference_hashes = {r['instance']: r['initial_hash'] for r in read(workspace/'results/packet_1/stages/1A.jsonl') if r['arm'] == 'T+'}
        instances = []
        for family in families:
            for tier in ('2K', '36K'):
                uid = f'{family}-{tier}'
                snapshot = json.loads((workspace/'state/formal_snapshots'/(uid+'.json')).read_text())
                record = dict(instance=uid, metadata_tokens=tokens(metadata(snapshot)), handle_rows=[h['row_count'] for h in snapshot])
                spec = specs[family]
                if tier == '2K':
                    record['read_reference'] = solve(snapshot, spec, gold[uid])
                else:
                    path = reference(snapshot, spec, 'H-NoAgg')
                    record['noagg_reference'] = dict(feasible=path['feasible'], calls=len(path['calls']), rounds=path['rounds'], correct=path['value']==gold[uid])
                views = {}
                previous = set()
                for cap in (0, 300, 600, 1200, 2400):
                    if cap:
                        text, details = preview(snapshot, cap)
                        counts = details['retained']
                        require(tokens(text)<=cap, uid)
                    else:
                        text, counts = metadata(snapshot), [0]*len(snapshot)
                    selected, covered, required, revisions = selection(snapshot, counts, spec)
                    views[str(cap)] = dict(hash=sha(text), proxy_tokens=tokens(text), rows=sum(counts), counts=counts, protected_records=covered, required_records=required, protected_revision_records=revisions, nested_with_previous=previous<=selected)
                    previous = selected
                require(views['1200']['hash']==reference_hashes[uid]==sha(initial(snapshot, 'T+')), uid)
                record['previews'] = views
                instances.append(record)
        require(instances==expected['instances'], 'Archived feasibility path or preview differs')
        high=[r for r in instances if 'noagg_reference' in r]
        checks=dict(read_feasible=sum(r['read_reference']['feasible'] for r in instances if 'read_reference' in r),
                    noagg_feasible=sum(r['noagg_reference']['correct'] and r['noagg_reference']['feasible'] for r in high),
                    compat_1200=len(instances),rows_by_cap={},nested_violations=sum(not v['nested_with_previous'] for r in high for v in r['previews'].values()))
        for cap in high[0]['previews']:
            rows=[r['previews'][cap]['rows'] for r in high]
            checks['rows_by_cap'][cap]=[min(rows),max(rows)]
        require(checks==expected['checks'], 'Feasibility aggregates differ')
        print(json.dumps(dict(status='PASS',model_calls=0,checks=checks),sort_keys=True))

if __name__=='__main__':
    main()
