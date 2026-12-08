"""Recompute the capability, preview-budget and aggregation tables without network access."""
import csv
import json
from pathlib import Path
import shutil
from zipfile import ZipFile


def replay(root, workspace, output):
    from reproduction.extension.analyze_completed import project, tables, dump_csv, render
    from collections import Counter
    public = root/'reproduction/extension'
    refs = workspace/'extensions/e1'; refs.mkdir(parents=True, exist_ok=True)
    for name in ('task_manifest.json', 'queue_manifest.json'):
        shutil.copyfile(public/name, refs/name)
    shutil.copyfile(public/'feasibility.json', refs/'feasibility_report.json')
    dest=workspace/'results/extension_e1';dest.mkdir(parents=True,exist_ok=True)
    with ZipFile(root/'evidence/extension.zip') as archive:
        for stage in ('A1','B','A2'):
            n=stage+'.jsonl'
            (dest/n).write_bytes(archive.read(n))
    rows=project(workspace);cells,comparisons=tables(rows)
    output.mkdir(exist_ok=True,parents=True)
    dump_csv(output/'outcomes.csv',rows);dump_csv(output/'cells.csv',cells);dump_csv(output/'contrasts.csv',comparisons)
    counts=Counter((r['stage'],r['arm'],r['failure_reason'],r['sufficient_read']) for r in rows)
    dump_csv(output/'error_counts.csv',[dict(stage=s,arm=a,terminal=t,sufficient_read=e,n=n) for (s,a,t,e),n in sorted(counts.items())])
    import pandas as pd
    for n in ('outcomes','cells','contrasts','error_counts'):
        a=pd.read_csv(output/(n+'.csv'));b=pd.read_csv(root/'results/extension'/(n+'.csv'))
        pd.testing.assert_frame_equal(a,b,check_exact=False,rtol=1e-10,atol=1e-10)
    render(cells,output/'budget-response.pdf')
    return {'extension_trajectories':len(rows),'extension_cells':len(cells),'extension_paired_rows':len(comparisons)}
