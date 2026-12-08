"""Optional download of pinned upstream originals, independently verified against archived SHA-256."""
import argparse,json,sys
from pathlib import Path
from zipfile import ZipFile
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'src'))
from formal import sources
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    sources.DIR=args.output.resolve();sources.DIR.mkdir(parents=True,exist_ok=True)
    with ZipFile(root/'evidence/frozen.zip') as z:records=json.loads(z.read('results/formal_build/sources.json'))
    expected={r['file']:r for r in records}
    for n in sources.INPUTS:
        r=sources.acquire(n)
        if r.get('status')!='verified' or r['sha256']!=expected[n]['sha256']:raise RuntimeError('Unverified source '+n)
        print(n,r['sha256'])
if __name__=='__main__':main()
