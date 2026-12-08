"""Acquire official, version-pinned input files. No model calls or credentials."""
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

from qtm.api import tls_context
from qtm.common import ROOT, load, jsonfile

DIR = ROOT/"state/formal_sources"
OUTPUT = ROOT/"results/formal_build"
AIR = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/a61474221b74d1acec6871f8fd18303127723c98/"
BALL = "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/1dcc2bf5f955cc1224a3e1307256e1fe86b68dae/csv/Lahman/"
FDC = "https://fdc.nal.usda.gov/fdc-datasets/"
INPUTS = {
    "airports.csv":(AIR+"airports.csv","265615524c2ed8baa85555e6a9f48d7cdeaecf25"),
    "regions.csv":(AIR+"regions.csv","c3faaed3064b0a9f557429756dfc8c185bb76010"),
    "runways.csv":(AIR+"runways.csv","db32c042c2e88c71c32c9f2e816403f0fe0489fa"),
    "teams.csv":(BALL+"Teams.csv","dd36e8dd0557f9beaaaa6b0c112dedf51ffc1890"),
    "franchises.csv":(BALL+"TeamsFranchises.csv","98842b26c0be538c181ec4b551fab9b2f5065e25"),
    "batting.csv":(BALL+"Batting.csv","3e84c3dcac7c1eae1c958f16730e622f5a07f346"),
    "sr_legacy.zip":(FDC+"FoodData_Central_sr_legacy_food_csv_2018-04.zip",None),
    "support_2019.zip":(FDC+"FoodData_Central_Supporting_Data_csv_%202019-04-02.zip",None),
}


def inventory(path, expected):
    raw=path.read_bytes()
    result={"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()}
    if expected:
        actual=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        if actual!=expected:
            raise ValueError("Pinned Git blob does not match")
        with io.TextIOWrapper(io.BytesIO(raw),encoding="utf-8-sig",newline="") as f:
            reader=csv.reader(f)
            result.update(blob=actual,columns=next(reader),rows=sum(1 for _ in reader))
    else:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if z.testzip() is not None:
                raise ValueError("USDA zip CRC mismatch")
            relevant={"food.csv","sr_legacy_food.csv","food_nutrient.csv","nutrient.csv","food_category.csv"}
            result["tables"]={}
            for member in z.namelist():
                name=Path(member).name
                if name not in relevant:continue
                data=z.read(member)
                reader=csv.reader(io.TextIOWrapper(io.BytesIO(data),encoding="utf-8-sig",newline=""))
                result["tables"][name]=dict(columns=next(reader),rows=sum(1 for _ in reader),
                                         member=member,sha256=hashlib.sha256(data).hexdigest())
            if not result["tables"]:raise ValueError("No expected USDA table")
    return result


def acquire(key):
    url,blob=INPUTS[key]
    path=DIR/key
    existing=ROOT/"data/source"/key
    try:
        if not path.exists():
            # Only reuse files whose full bytes match immutable upstream identities.
            if key in ("regions.csv","teams.csv","franchises.csv"):
                inventory(existing,blob)
                shutil.copyfile(existing,path)
            else:
                req=urllib.request.Request(url,headers={"User-Agent":"QueryableToolMemory/1.0 dataset retrieval"})
                with tempfile.NamedTemporaryFile(dir=DIR,delete=False) as tmp:
                    stage=Path(tmp.name)
                    try:
                        with urllib.request.urlopen(req,timeout=18,context=tls_context()) as remote:
                            shutil.copyfileobj(remote,tmp)
                        tmp.flush()
                        inventory(stage,blob)
                        stage.replace(path)
                    finally:
                        stage.unlink(missing_ok=True)
        return dict(file=key,url=url,status="verified",**inventory(path,blob))
    except (OSError,ValueError,zipfile.BadZipFile) as exc:
        return dict(file=key,url=url,status="unavailable",error=type(exc).__name__+" "+str(exc)[:180])


def run():
    if load(ROOT/"results/packet_0r_cal1/metrics.json")["status"]!="PASS":
        raise SystemExit("Formal inputs require Gate 0R PASS")
    DIR.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows=list(pool.map(acquire,INPUTS))
    jsonfile(OUTPUT/"sources.json",rows)
    for r in rows:print(r["file"],r["status"],r.get("rows",r.get("error","")))
    return rows


if __name__=="__main__":
    run()
