"""Post-hoc audit of bytes actually rendered before the executor's first call.

Run at repository root with: python -B -m analysis.diagnostic_d1.coverage
All inputs are read-only. Outputs go to the diagnostic review directory.
"""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import tarfile

from qtm.common import encode, sha
from qtm.tokens import tokens
from qtm_v2.feedback import INSTRUCTION, VERIFY, initial, render_summary

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'reports/diagnostic_d1'
STAGES = ('1A', '1B', '1C', '1D', '2A')
LOADS = ('2K', '12K', '36K')
REPS = ('R', 'T', 'H', 'S')
ROLES = ('fact', 'dimension', 'revision')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def lines(name):
    with (ROOT / name).open() as stream:
        for line in stream:
            yield json.loads(line)


def save_rows(name, rows):
    with (OUT / name).open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def stages():
    stream = defaultdict(list)
    for stage in STAGES:
        packet = 2 if stage == '2A' else 1
        for obj in lines(f'results/packet_{packet}/stages/{stage}.jsonl'):
            require(stage == obj['stage'], 'Wrong stage')
            prompt = obj['trace'][0]['usage']['prompt_tokens']
            require(prompt == obj['initial_provider_tokens'], 'Provider count mismatch')
            stream[obj['instance']].append({k: obj[k] for k in (
                'stage', 'arm', 'binding', 'initial_hash', 'snapshot_hash',
                'summary_id', 'initial_proxy_tokens', 'semantic_correct', 'strict_correct',
                'initial_provider_tokens')} | {'first_messages_hash':obj['trace'][0]['body_message_hash']})
    return stream


def role_for(table, spec):
    fact, dimension, group, revision = spec['names']
    return {fact: 'fact', dimension: 'dimension', group: 'dimension', revision: 'revision'}[table]


def reference_columns(snap, reference):
    """Name fields explicitly used by this instance's frozen H solvability path."""
    handles = {h['handle_id']: h for h in snap}
    columns = defaultdict(set)
    for call in reference['calls']:
        args = call['args']
        if call['tool'] == 'calculate':
            continue
        handle = handles[args['handle_id']]
        used = {f['col'] for f in args.get('filters', [])}
        used.update(args.get('columns', []))
        used.update(args.get('group_by') or [])
        used.update(term['col'] for term in args.get('sort_by', []))
        if args.get('target_col') is not None:
            used.add(args['target_col'])
        require(used <= set(handle['schema']), 'Reference uses unregistered field')
        columns[handle['table']].update(used)
    require(all(columns[h['table']] for h in snap), 'Missing reference columns for table')
    return columns


def snapshot_index(snap, spec, manifest, oracle):
    protected = {t: set(rows) for t, rows in spec['protected_hashes'].items()}
    held = oracle['table_removal']['individual_deletion_changes']
    require(set(held) == set.union(*protected.values()), 'Row-deletion annotation mismatch')
    positions = {s['table']: s for s in manifest['tables']}
    index = {}
    for h in snap:
        t = h['table']
        rows = {sha(encode(row)): row for row in h['rows']}
        require(len(rows) == h['row_count'] == len(h['rows']), 'Nonunique snapshot row')
        require(protected[t] <= rows.keys(), 'Protected row absent')
        idxs = [i for i, code in enumerate(rows) if code in protected[t]]
        require(idxs == positions[t]['positions'], 'Row positions do not match manifest')
        require(len(idxs) == positions[t]['protected'], 'Row annotation count mismatch')
        index[t] = rows
    require(set(index) == set(protected), 'Protected tables mismatch')
    return index, protected, held


def visible_rows(text, rep, snap, index):
    """Parse complete displayed row objects in their rendered handle context."""
    shown = {h['table']: set() for h in snap}
    by_handle = {h['handle_id']: h for h in snap}
    table = None
    touched = set()
    for line in text.splitlines():
        if line == '[rows omitted]':
            require(rep == 'T' and table is not None, 'Unexpected omission marker')
            continue
        obj = json.loads(line)
        if 'handle_id' in obj:
            h = by_handle[obj['handle_id']]
            table = h['table']
            require(obj['table'] == table and obj['schema'] == h['schema']
                    and obj['row_count'] == len(index[table]), 'Schema or table mismatch')
            require(table not in touched, 'Duplicate handle header')
            touched.add(table)
            rows = obj['samples'] if rep == 'H' else []
        else:
            require(rep in ('R','T') and table is not None, 'Row outside table')
            rows = [obj]
        for row in rows:
            code = sha(encode(row))
            require(code in index[table] and row == index[table][code], 'Foreign/incomplete row')
            require(code not in shown[table], 'Duplicate displayed row')
            shown[table].add(code)
    require(touched == set(index), 'Missing rendered handle')
    return shown


def coverage_class(covered, total):
    if covered is None:
        return 'unknown'
    require(total > 0 and 0 <= covered <= total, 'Bad denominator')
    if covered == total:
        return 'full'
    if covered == 0:
        return 'zero'
    return 'partial'


def measure(common, spec, snap, rep, text, index, protected, held, columns):
    shown = visible_rows(text, rep, snap, index) if rep != 'S' else None
    rec = dict(common, representation=rep, initial_hash=sha(text),
               initial_proxy_tokens=tokens(text), initial_bytes=len(text.encode()))
    tables = []
    for h in snap:
        table = h['table']
        role = role_for(table, spec)
        expected = protected[table]
        seen = shown[table] & expected if shown is not None else None
        count = len(seen) if seen is not None else None
        used = sorted(columns[table])
        tables.append(dict(common, representation=rep, role=role, table=table,
                           protected_total=len(expected), protected_covered=count,
                           coverage_class=coverage_class(count, len(expected)),
                           all_rows_shown=len(shown[table]) if shown is not None else None,
                           reference_fields='|'.join(used),
                           reference_field_cells_total=len(expected)*len(used),
                           reference_field_cells_covered=count*len(used) if seen is not None else None,
                           deletion_sensitive_total=sum(held[k] for k in expected),
                           deletion_sensitive_covered=sum(held[k] for k in seen) if seen is not None else None))
    for field in ('protected_total', 'protected_covered', 'reference_field_cells_total',
                  'reference_field_cells_covered', 'deletion_sensitive_total', 'deletion_sensitive_covered'):
        rec[field] = None if shown is None and field.endswith('_covered') else sum(t[field] for t in tables)
    rec['coverage_class'] = coverage_class(rec['protected_covered'], rec['protected_total'])
    rec['sufficiency'] = 'unknown' if rep == 'S' else 'not_inferred_from_coverage'
    for role in ROLES:
        selected = [t for t in tables if t['role'] == role]
        rec[f'{role}_total'] = sum(t['protected_total'] for t in selected)
        rec[f'{role}_covered'] = sum(t['protected_covered'] for t in selected) if shown is not None else None
        rec[f'{role}_shown'] = sum(t['all_rows_shown'] for t in selected) if shown is not None else None
    return rec, tables


def render_cache(snap, records):
    cache = {(rep, 'late'): initial(snap, arm) for rep, arm in
             (('R','R0'), ('T','T0'), ('H','H'), ('H-Opaque','H-Opaque'))}
    for binding, summary in records.items():
        fresh = render_summary(snap, summary['raw'])
        for field in ('text','initial_hash','rendered_tokens','fallback','invalid_blocks','render_dropped_blocks','complete_structure'):
            require(fresh[field] == summary[field], 'Summary render differs: '+field)
        require(sha(summary['raw']) == summary['raw_hash'], 'LLM-generated summary raw hash mismatch')
        cache['S', binding] = initial(snap, 'S0', summary)
    return cache


def rep_of(arm):
    if arm == 'H-Opaque':
        return arm
    return arm[0]


def paired_coverage(rows):
    main = {(r['stage'], r['instance'], r['arm']): r for r in rows}
    results = []
    for stage, reps in (('1A', ('R','T','S')), ('1B', ('S',)), ('2A', ('R',))):
        for rep in reps:
            for load in LOADS:
                pairs = [(v, main[stage,i,rep+'+']) for (s,i,arm),v in main.items()
                         if s==stage and arm==rep+'0' and v['load']==load]
                require(all(a['initial_hash']==b['initial_hash'] for a,b in pairs),'Unmatched initial bytes')
                for level in ('full','partial','zero','unknown'):
                    subset = [(a,b) for a,b in pairs if a['coverage_class']==level]
                    r = dict(stage=stage,representation=rep,load=load,coverage_class=level,n=len(subset))
                    for endpoint in ('semantic','strict'):
                        off = sum(a[endpoint] for a,b in subset)
                        on = sum(b[endpoint] for a,b in subset)
                        gains = sum(b[endpoint] and not a[endpoint] for a,b in subset)
                        losses = sum(a[endpoint] and not b[endpoint] for a,b in subset)
                        r.update({f'{endpoint}_off':off, f'{endpoint}_on':on,
                                  f'{endpoint}_store_only':gains, f'{endpoint}_context_only':losses,
                                  f'{endpoint}_both_correct':on-gains,
                                  f'{endpoint}_both_incorrect':len(subset)-on-losses,
                                  f'{endpoint}_delta_pp':100*(on-off)/len(subset) if subset else None})
                    results.append(r)
    return results


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    manifests = list(lines('results/packet_1/task_manifest.jsonl'))
    specs = {r['base']:r for r in lines('private/formal/task_spec.jsonl')}
    oracles = {r['instance']:r for r in lines('private/formal/oracles.jsonl')}
    current = {r['instance']:r for r in lines('results/formal_build/instance_features.jsonl')}
    summaries = defaultdict(dict)
    for binding in ('late','early'):
        for r in lines(f'results/packet_1/stages/{binding}.jsonl'):
            require(binding not in summaries[r['instance']], 'Duplicate stored summary')
            summaries[r['instance']][binding]=r
    observed = stages()
    instances, tables, all_arms, mentions = [], [], [], []
    with tarfile.open(ROOT/'archive/formal/snapshots.tar.gz','r:gz') as archive:
        for m in manifests:
            i = m['instance']
            spec = specs[m['base']]
            snap = json.loads(archive.extractfile(f'state/formal_snapshots/{i}.json').read())
            digest = sha(encode(snap))
            require(digest == m['snapshot_hash'], 'Snapshot manifest mismatch')
            idx, prot, held = snapshot_index(snap,spec,m,oracles[i])
            cols = reference_columns(snap,oracles[i]['reference']['H'])
            cache = render_cache(snap,summaries[i])
            require(sha(cache['R','late'])==m['raw_hash'], 'Raw manifest mismatch')
            common={k:m[k] for k in ('instance','base','type','domain','load')}
            for binding, summary in summaries[i].items():
                notes = []
                for line in summary['text'].splitlines():
                    if line.startswith('{'):
                        item = json.loads(line)
                        if 'note' in item:
                            notes.append(' '.join(item['note'].casefold().split()))
                named = spec['route'] in ('name','group') and isinstance(spec['anchor'], str)
                anchor = ' '.join(spec['anchor'].casefold().split()) if named else ''
                literal = any(anchor in note for note in notes) if named else None
                mentions.append(dict(common,binding=binding,route=spec['route'],
                                     eligible_named_anchor=int(named),visible_notes=len(notes),
                                     anchor_substring_present=int(literal) if named else None,
                                     sufficiency='unknown'))

            measures = {}
            for rep in REPS:
                rec, per_table = measure(common,spec,snap,rep,cache[rep,'late'],idx,prot,held,cols)
                measures[rep] = rec
                tables.extend(per_table)
                instances.append(rec)
            for rep in ('T','H'):
                rec = measures[rep]
                prior = current[i]
                require(rec['protected_total']==prior['protected_records']
                        and rec['initial_hash']==prior[rep.lower()+'_hash']
                        and rec['protected_covered']/rec['protected_total']==prior[rep.lower()+'_protected_coverage'],
                        'Independent displayed-row counts disagree with previous features')
            hashes = {key:(sha(txt),tokens(txt),len(txt.encode())) for key,txt in cache.items()}
            main_arms = {}
            for r in sorted(observed[i],key=lambda a:(a['stage'],a['arm'])):
                rep, binding = rep_of(r['arm']), r['binding']
                h,proxy,size=hashes[rep,binding]
                system = INSTRUCTION + ('\n'+VERIFY if r['arm']=='S+Verify' else '')
                first_messages = [dict(role='system',content=system),
                                  dict(role='user',content=cache[rep,binding]+'\nQuestion: '+m['question'])]
                require(sha(encode(first_messages)) == r['first_messages_hash'], 'First actual message hash mismatch')
                if rep=='S':
                    require(r['summary_id']==summaries[i][binding]['id'],'Mismatched cached summary')
                require(digest==r['snapshot_hash'] and h==r['initial_hash'] and proxy==r['initial_proxy_tokens'],
                        'Recorded initial input differs from reconstructed rendering')
                coverage = 'zero' if rep=='H-Opaque' else measures[rep]['coverage_class']
                a=dict(common,stage=r['stage'],arm=r['arm'],representation=rep,binding=binding,
                       coverage_class=coverage,initial_hash=h,first_messages_hash=r['first_messages_hash'],initial_bytes=size,initial_proxy_tokens=proxy,
                       first_request_provider_prompt_tokens=r['initial_provider_tokens'],
                       feedback_only_provider_tokens=None,semantic=int(r['semantic_correct']),strict=int(r['strict_correct']))
                all_arms.append(a)
                if r['stage']=='1A': main_arms[r['arm']]=a
            for rep,rec in measures.items():
                for suffix, ar in (('off',rep+'0'),('on','H' if rep=='H' else rep+'+')):
                    for key in ('semantic','strict','first_request_provider_prompt_tokens'):
                        rec[f'{key}_{suffix}']=main_arms[ar][key] if ar in main_arms else None
    require(len(instances)==720 and len(all_arms)==2160 and sum(map(len,summaries.values()))==270,'Incomplete input set')
    paired=paired_coverage(all_arms)
    save_rows('coverage_instances.csv',instances)
    save_rows('coverage_tables.csv',tables)
    save_rows('coverage_summary_text.csv',mentions)
    save_rows('coverage_arms.csv',all_arms)
    save_rows('coverage_strata_paired.csv',paired)
    subset=[r for r in instances if (r['representation'],r['load'],r['coverage_class'])==('T','36K','zero')]
    save_rows('coverage_36k_zero_preview.csv',subset)
    counts=Counter((r['representation'],r['load'],r['coverage_class']) for r in instances)
    strata=[dict(representation=rep,load=load,**{c:counts[rep,load,c] for c in ('full','partial','zero','unknown')})
            for rep in REPS for load in LOADS]
    save_rows('coverage_strata_counts.csv',strata)
    return strata,paired


if __name__=='__main__':
    summary,matched=run()
    print(json.dumps(summary))
    print(json.dumps([r for r in matched if r['stage']=='1A' and r['load']=='36K' and r['n']]))
