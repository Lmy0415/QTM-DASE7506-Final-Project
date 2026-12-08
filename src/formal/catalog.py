"""Transform pinned domain sources into linked tables. Each fact has a stable native primary key."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import csv
import io
from pathlib import Path
import zipfile

from qtm.common import sha, load
from qtm.dataset import dev
from .sources import DIR, OUTPUT


@dataclass
class Catalog:
    domain: str
    facts_name: str
    dims_name: str
    groups_name: str
    pk: str
    fk: str
    group: str
    label: str
    group_label: str
    facet: str
    x: str
    y: str
    facts: list
    dims: dict
    groups: dict


def raw(name):
    with (DIR/name).open(encoding="utf-8-sig",newline="") as f:
        yield from csv.DictReader(f)


def aviation():
    groups={r["code"]:dict(region_code=r["code"],region_name=r["name"],country_code=r["iso_country"])
            for r in raw("regions.csv") if not dev("air",r["code"]) and r["name"]}
    dims={int(r["id"]):dict(airport_id=int(r["id"]),ident=r["ident"],region_code=r["iso_region"],facility_type=r["type"],
                            name=r["name"]) for r in raw("airports.csv") if r["iso_region"] in groups and r["ident"]}
    facts=[dict(runway_id=int(r["id"]),airport_id=int(r["airport_ref"]),width_ft=int(r["width_ft"]),length_ft=int(r["length_ft"]),
                surface=r["surface"],lighted=int(r["lighted"] or 0))
           for r in raw("runways.csv") if int(r["airport_ref"]) in dims and r["width_ft"] and r["length_ft"]
           and int(r["width_ft"])>0 and int(r["length_ft"])>0]
    return Catalog("aviation","runways","airports","regions","runway_id","airport_id","region_code","ident","region_name",
                   "facility_type","width_ft","length_ft",facts,dims,groups)


def baseball():
    groups={r["franchID"]:dict(franchise_id=r["franchID"],franchise_name=r["franchName"],active=r["active"])
            for r in raw("franchises.csv") if not dev("ball",r["franchID"]) and r["franchName"]}
    teams=list(raw("teams.csv"))
    def season(r):return r["yearID"]+"-"+r["lgID"]+"-"+r["teamID"]
    allowed={season(r):r["franchID"] for r in teams if r["franchID"] in groups}
    # Team seasons have a native year/league/team tuple. Exclude players with any non-held-out or unresolved stint.
    bats=list(raw("batting.csv"))
    blocked={r["playerID"] for r in bats if season(r) not in allowed}
    dims={season(r):dict(season_id=season(r),season_label=r["yearID"]+" "+r["name"],franchise_id=r["franchID"],
                         year=int(r["yearID"]),league=r["lgID"]) for r in teams if season(r) in allowed}
    facts=[dict(stint_id=int(r["rownames"]),season_id=season(r),games=int(r["G"]),hits=int(r["H"]),
                player_id=r["playerID"],stint=int(r["stint"])) for r in bats if r["playerID"] not in blocked
           and r["G"] and r["H"] and int(r["G"])>0 and int(r["H"])>0]
    return Catalog("baseball","batting_stints","team_seasons","franchises","stint_id","season_id","franchise_id","season_label",
                   "franchise_name","league","games","hits",facts,dims,groups)


def foods():
    with zipfile.ZipFile(DIR/"sr_legacy.zip") as z:
        def rows(name):
            member=next(p for p in z.namelist() if Path(p).name==name)
            with z.open(member) as src, io.TextIOWrapper(src,encoding="utf-8-sig",newline="") as f:
                yield from csv.DictReader(f)
        mg={r["id"]:r["name"] for r in rows("nutrient.csv") if r["unit_name"]=="MG"}
        groups={int(r["id"]):dict(category_id=int(r["id"]),category_name=r["description"],category_code=r["code"]) for r in rows("food_category.csv")}
        dims={int(r["fdc_id"]):dict(food_id=int(r["fdc_id"]),description=r["description"],category_id=int(r["food_category_id"]),
                                    publication_date=r["publication_date"]) for r in rows("food.csv") if r["food_category_id"]
              and int(r["food_category_id"]) in groups and int(sha("food|"+r["fdc_id"])[:8],16)%5>=3}
        facts=[]
        for r in rows("food_nutrient.csv"):
            if int(r["fdc_id"]) not in dims or r["nutrient_id"] not in mg or not r["amount"]:continue
            # Each integer tick is one millionth of one mg per 100g of food. Exclude nonpositive and nonintegral values.
            exact=Decimal(r["amount"])*1_000_000
            if exact<=0 or exact!=exact.to_integral_value():continue
            facts.append(dict(entry_id=int(r["id"]),food_id=int(r["fdc_id"]),nutrient_id=int(r["nutrient_id"]),
                              amount_millionths_mg=int(exact),nutrient_name=mg[r["nutrient_id"]]))
    return Catalog("food","nutrient_entries","foods","food_categories","entry_id","food_id","category_id","description",
                   "category_name","publication_date","nutrient_id","amount_millionths_mg",facts,dims,groups)


def catalogs():
    from .sources import inventory
    for r in load(OUTPUT/"sources.json"):
        if r["file"]=="support_2019.zip":continue
        if r["status"]!="verified":raise ValueError("Missing pinned source: "+r["file"])
        from hashlib import sha256
        if sha256((DIR/r["file"]).read_bytes()).hexdigest()!=r["sha256"]:raise ValueError("Source hash mismatch")
    return [aviation(),baseball(),foods()]
