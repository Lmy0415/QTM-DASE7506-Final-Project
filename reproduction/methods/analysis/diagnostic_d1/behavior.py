"""Post-hoc Flash 36K paired H/preview diagnosis from frozen rows and initial coverage.

Run coverage.py first. All output paths are confined to reports/diagnostic_d1.
"""
import csv
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from formal.evidence import audit
from qtm.common import encode, sha

OUT = ROOT / "reports/diagnostic_d1"
ARMS = ("H", "T+")
GROUPS = ("both_correct", "H_only", "T+_only", "both_incorrect")
READS = {"aggregate_obs", "read_page", "query_obs"}
INIT_COUNTS = ("protected_covered", "protected_total", "reference_field_cells_covered",
               "reference_field_cells_total", "fact_covered", "fact_total", "dimension_covered",
               "dimension_total", "revision_covered", "revision_total", "revision_shown",
               "fact_shown", "dimension_shown", "initial_proxy_tokens", "initial_bytes")


def json_lines(name):
    with (ROOT / name).open() as stream:
        return [json.loads(line) for line in stream]


def read_csv(name):
    with (OUT / name).open(newline="") as stream:
        return list(csv.DictReader(stream))


def save_csv(name, rows):
    with (OUT / name).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def classify(event):
    if not event["attempted"]:
        return "rejected"
    if not event["succeeded"]:
        return "dispatched_error"
    if event["name"] not in READS:
        return "metadata" if event["name"] == "describe_obs" else "arithmetic"
    return "returned_rows" if event["result"]["rows"] else "returned_empty"


def trace_summary(record, snapshot, spec, expected_value, discordant):
    tables = {x["handle_id"]: x["table"] for x in snapshot}
    rev_name = spec["names"][3]
    revision_rows = next((x["rows"] for x in snapshot if x["table"] == rev_name), [])
    revision_cols = [spec["pk"], "revision", "status"]
    if spec["rule"] == "effective_day":
        revision_cols.append("effective_day")
    rev_index = {tuple(r[k] for k in revision_cols): sha(encode(r)) for r in revision_rows}
    assert len(rev_index) == len(revision_rows)
    protected = set(spec["protected_hashes"].get(rev_name, []))
    acquired = set()
    events, trace = [], []
    counts = Counter()
    for turn, item in enumerate(record["trace"], 1):
        for ordinal, e in enumerate(item["events"], 1):
            tool = e["name"]
            category = classify(e)
            counts[category] += 1
            if e["succeeded"]:
                counts["success_" + tool] += 1
            try:
                args = json.loads(e["arguments"])
            except (TypeError, ValueError):
                args = None
            tbl = tables.get((args or {}).get("handle_id"), "")
            result = e["result"]
            rows = result.get("rows", [])
            supported = set()
            if e["succeeded"] and tbl == rev_name and tool in {"read_page", "query_obs"}:
                for row in rows:
                    if set(revision_cols) <= row.keys():
                        identity = tuple(row[k] for k in revision_cols)
                        assert identity in rev_index
                        supported.add(rev_index[identity])
            acquired.update(protected & supported)
            events.append(dict(base=record["base"], arm=record["arm"], turn=turn,
                               ordinal=ordinal, tool=tool, table=tbl, category=category,
                               returned_result_rows=len(rows) if tool in READS and e["succeeded"] else "",
                               revision_rows_identifiable=len(supported),
                               protected_revision_rows_returned=len(supported & protected),
                               has_more=result.get("has_more", ""), length_truncated=result.get("length_truncated", "")))
            if discordant:
                trace.append(dict(turn=turn, ordinal=ordinal, tool=tool, table=tbl, category=category,
                                  arguments=args if args is not None else e["arguments"], result=result))
    checked = audit(record["trace"], snapshot, spec)
    assert all(record[k] == v for k, v in checked.items())
    assert len(events) == record["proposed"]
    assert record["attempted"] == record["proposed"] - counts["rejected"]
    assert record["succeeded"] == record["attempted"] - counts["dispatched_error"]
    assert record["initial_provider_tokens"] == record["trace"][0]["usage"]["prompt_tokens"]
    terminal_class = ("correct" if record["semantic_correct"] else
                      "unparseable" if record["semantic_value"] is None else "incorrect_integer")
    assert (record["semantic_value"] == expected_value) == record["semantic_correct"]
    detail = dict(terminal_class=terminal_class, terminal_reason=record["terminal"],
                  format_class=record["format_class"], semantic=int(record["semantic_correct"]),
                  strict=int(record["strict_correct"]), semantic_value=record["semantic_value"],
                  oracle_value=expected_value, provider_first_prompt_tokens=record["initial_provider_tokens"],
                  e2e_tokens=record["e2e_tokens"], requests=record["requests"], rounds=record["rounds"],
                  calls_proposed=len(events), calls_dispatched=record["attempted"], calls_succeeded=record["succeeded"],
                  calls_rejected=counts["rejected"], dispatched_errors=counts["dispatched_error"],
                  selection_reads_succeeded=counts["returned_rows"]+counts["returned_empty"],
                  returned_rows_calls=counts["returned_rows"], returned_empty_calls=counts["returned_empty"],
                  audit_nonempty=checked["nonempty_reads"], audit_empty=checked["empty_reads"],
                  successful_query_obs=counts["success_query_obs"], successful_aggregate_obs=counts["success_aggregate_obs"],
                  successful_read_page=counts["success_read_page"], successful_describe_obs=counts["success_describe_obs"],
                  successful_calculate=counts["success_calculate"],
                  acquired_protected_revision=len(acquired), certified_protected_rows=checked["protected_rows_supported"],
                  certified_sufficient=int(checked["sufficient_read"]), any_related=int(checked["related_reads_present"]),
                  exact_fact_aggregate=int(checked["exact_fact_aggregate"]))
    return detail, events, trace


def group_for(h, t):
    if h: return "both_correct" if t else "H_only"
    return "T+_only" if t else "both_incorrect"


def distribution(rows, key):
    vals = [r[key] for r in rows]
    return "" if not vals else json.dumps(dict(sorted(Counter(vals).items())), separators=(",", ":"))


def aggregate(all_rows):
    output = []
    for group in ("all", *GROUPS):
        for kind in ("all", "F", "J", "C"):
            for arm in ARMS:
                rows = [r for r in all_rows if (group == "all" or r["group"] == group)
                        and (kind == "all" or r["type"] == kind) and r["arm"] == arm]
                rev = [r for r in rows if r["revision_total"]]
                summary = dict(group=group, type=kind, arm=arm, n=len(rows), revision_tasks=len(rev))
                for k in ("semantic", "strict", "certified_sufficient", "any_related", "exact_fact_aggregate"):
                    summary[k+"_n"] = sum(r[k] for r in rows)
                for k in ("coverage_class", "terminal_class", "format_class", "terminal_reason",
                          "protected_covered", "revision_covered", "acquired_protected_revision",
                          "calls_dispatched", "selection_reads_succeeded", "audit_nonempty"):
                    summary[k+"_distribution"] = distribution(rows, k)
                summary.update({k+"_n": sum(r[k] > 0 for r in rows) for k in
                                ("protected_covered","revision_covered","revision_shown","acquired_protected_revision",
                                 "returned_rows_calls","returned_empty_calls","audit_nonempty","audit_empty","dispatched_errors","calls_rejected")})
                summary["all_protected_revision_acquired_n"] = sum(r["acquired_protected_revision"] == r["revision_total"] for r in rev)
                summary["incorrect_integer_n"] = sum(r["terminal_class"] == "incorrect_integer" for r in rows)
                summary["unparseable_n"] = sum(r["terminal_class"] == "unparseable" for r in rows)
                for k in (*INIT_COUNTS, "provider_first_prompt_tokens", "e2e_tokens","calls_proposed","calls_dispatched","calls_succeeded",
                          "calls_rejected","dispatched_errors","rounds","requests","selection_reads_succeeded",
                          "returned_rows_calls","returned_empty_calls","audit_nonempty","audit_empty","successful_query_obs",
                          "successful_aggregate_obs","successful_read_page","successful_describe_obs","successful_calculate",
                          "acquired_protected_revision","certified_protected_rows"):
                    x = [r[k] for r in rows]
                    summary[k+"_sum"] = sum(x)
                    summary[k+"_mean"] = statistics.mean(x) if x else ""
                    summary[k+"_median"] = statistics.median(x) if x else ""
                    summary[k+"_min"] = min(x) if x else ""
                    summary[k+"_max"] = max(x) if x else ""
                output.append(summary)
    return output


CASE_NOTES = {
    "B13": "Both runs resolved airport YPPD and their MIN calls returned 3,281. H placed the correct integer in a Markdown-fenced JSON object, which the frozen parser rejects. T+ returned a strict JSON object.",
    "B14": "Both runs read four fact rows and five revisions and submitted the same three lengths to the calculator. Both calculator returns were 7,775. H's subsequent terminal integer was 11,942 while T+ repeated 7,775.",
    "B16": "Both runs retrieved five lengths and five date-filtered changes. The 500-foot runway had a withdrawal on day 22 and an active higher revision on day 21. H returned 500. T+ passed four lengths to MIN and returned 1,690. The protected change that both date filters excluded was active on day 23, after the task cutoff.",
    "B17": "Both runs retrieved four eligible runways and five changes. Runway 237198 was withdrawn at revision 3. Two records without changes defaulted to active. H returned two. T+ listed three surviving IDs and returned three in a prose-wrapped JSON object.",
    "B18": "Both runs read four lengths and nine changes. Runway 270482 had an active revision 2. H identified it as the surviving runway and returned 37. T+'s terminal text declared all four withdrawn and returned zero. Both outputs had leading prose.",
    "B19": "H read six changes, then submitted three lengths to SUM and returned 19,843. T+ read five changes passing the date cutoff, followed by an empty query for two runway IDs. Its four-length SUM included an additional 10,203 and returned 30,046.",
    "B20": "H's two revision queries with limit 50 were rejected by the store as dispatched errors. It then read a broader slice and two pages, obtained certified support for 7/11 records, and returned four. T+ queried the four runway IDs, retrieved seven changes, obtained 11/11 and returned two.",
    "B34": "Both runs retrieved six stints and six changes. The 41-hit stint was withdrawn on day 26. Its active revision 4 belonged to day 25. H's MAX included 41 and returned 41. T+'s MAX excluded 41 and returned nine.",
    "B38": "Both runs retrieved seven stints and five changes for their IDs. The 98-hit stint was withdrawn at revision 2 and active at revision 3, outside the permitted cutoff. H's unadjusted maximum and terminal answer were both 98. T+ calculated the maximum of six other values and returned 35.",
}


def make_report(rows, summaries, case_data):
    summary = {(r["group"], r["type"], r["arm"]): r for r in summaries}
    counts = {group: summary[group,"all","H"]["n"] for group in GROUPS}
    lines = ["# H and queryable preview at 36K", "",
             "Post-hoc paired audit of all 60 largest-load Flash families. The groups follow the original semantic endpoint. "
             "The independent SQL/Python answer is the benchmark reference. The group totals are " +
             ", ".join(f"{v} {k.replace('_',' ')}" for k,v in counts.items()) + ".",
             "", "## Where disagreement occurs", "",
             "| Paired semantic result | All | Filter | Join | Exception |", "|---|---:|---:|---:|---:|"]
    for group in ("all", *GROUPS):
        lines.append("| "+" | ".join([group.replace("_"," "),*[str(summary[group,k,"H"]["n"]) for k in ("all","F","J","C")]])+" |")
    by_domain = {d: Counter(r["group"] for r in rows if r["arm"] == "H" and r["domain"] == d)
                 for d in sorted({r["domain"] for r in rows})}
    lines.extend(["", "| Domain | Families | Both correct | H only | T+ only | Both incorrect |", "|---|---:|---:|---:|---:|---:|"])
    for domain, count in by_domain.items():
        lines.append("| "+" | ".join([domain, str(sum(count.values())), *(str(count[g]) for g in GROUPS)])+" |")
    lines.extend(["", "## Initial view and later behavior", "",
                  "Each row below uses the arm's tasks in the indicated paired group. H contains schemas and up to two hash-selected examples per handle. "
                  "T+ uses a head/tail preview with the same store access. Prompt tokens include all input to the first request, including tool definitions and question. "
                  "Standalone initial-view token counts use the frozen proxy.", "",
                  "| Group | Arm | n | Mean initial proxy / first prompt tokens | Initial protected rows / total | Reference-used field cells seen / total | Tasks with any initial protected revision / C tasks |",
                  "|---|---|---:|---:|---:|---:|---:|"])
    for group in ("all", *GROUPS):
        for arm in ARMS:
            r=summary[group,"all",arm]
            if r["n"]:
                data=[f"{r['initial_proxy_tokens_mean']:.1f} / {r['provider_first_prompt_tokens_mean']:.1f}",
                      f"{r['protected_covered_sum']} / {r['protected_total_sum']}",
                      f"{r['reference_field_cells_covered_sum']} / {r['reference_field_cells_total_sum']}",
                      f"{r['revision_covered_n']} / {r['revision_tasks']}" if r["revision_tasks"] else "—"]
            else: data=["—"]*4
            lines.append("| "+" | ".join([group.replace("_"," "),arm,str(r["n"]),*data])+" |")
    lines.extend(["", "A field cell refers to one reference-used column for one protected record, using the recorded reference path definition in the initial-coverage audit. "
                  "These annotations do not establish which fields or protected records were indispensable to the answer. The CSV also separates fact, dimension and revision rows.", "",
                  "| Group | Arm | n | Mean calls dispatched / succeeded | Mean successful data reads / frozen nonempty reads | Complete retrieval certificate | Parsed wrong / unparseable | Strict correct |",
                  "|---|---|---:|---:|---:|---:|---:|---:|"])
    for group in ("all", *GROUPS):
        for arm in ARMS:
            r=summary[group,"all",arm]
            data=[f"{r['calls_dispatched_mean']:.2f} / {r['calls_succeeded_mean']:.2f}",
                  f"{r['selection_reads_succeeded_mean']:.2f} / {r['audit_nonempty_mean']:.2f}",
                  str(r["certified_sufficient_n"]),f"{r['incorrect_integer_n']} / {r['unparseable_n']}",str(r["strict_n"])] if r["n"] else ["—"]*5
            lines.append("| "+" | ".join([group.replace("_"," "),arm,str(r["n"]),*data])+" |")
    lines.extend(["", "Dispatched calls include failed tool invocations. Provider-proposed calls blocked before dispatch have their own count. "
                  "Successful data reads include successful query, page and aggregate calls, including empty results. A returned aggregate row can report COUNT zero. "
                  "The frozen nonempty-read measure also requires a matching source row. Metadata and calculator calls have separate columns. "
                  "The retrieval certificate applies the original projection and exact-aggregate rules to the trace, without counting initial feedback. A correct output can have an incomplete certificate.",
                  "", "## Revision exposure and reconciliation", ""])
    for arm in ARMS:
        rr=[r for r in rows if r['arm']==arm and r['type']=='C']
        initial=[r for r in rr if r['revision_covered']]
        no_init=[r for r in rr if not r['revision_covered']]
        acquired=[r for r in rr if r['acquired_protected_revision']==r['revision_total']]
        lines.append(f"- {arm} displayed at least one revision row (including background) for {sum(r['revision_shown']>0 for r in rr)}/{len(rr)} exception tasks. "
                     f"The initial view contained a protected revision on {len(initial)}/{len(rr)}. "
                     + (f"The reconciled integer matched the oracle in {sum(r['semantic'] for r in initial)}/{len(initial)} of those tasks. " if initial else "")
                     + (f"With zero initially visible protected revisions, the final integer matched in {sum(r['semantic'] for r in no_init)}/{len(no_init)}. " if no_init else "")
                     + f"Later reads returned all protected revisions with identifiable status, revision and applicable date for {len(acquired)}/{len(rr)} tasks. "
                     + (f"The final integer matched in {sum(r['semantic'] for r in acquired)}/{len(acquired)} of these." if acquired else ""))
    lines.extend(["", "Reconciliation success here means agreement of the terminal integer with the revision-aware oracle. The traces sometimes expose a conflicting calculator input or output. "
                  "A matching integer alone cannot establish the disposition assigned to every individual record. The nine discordances draw on one recorded run per arm, with both presentation and subsequent tool use observed.",
                  "", "## Every discordant family", "",
                  "Initial protected rows and revision rows refer to complete records in each first view. The certificate columns count protected records supported by subsequent reads. Each case has the full ordered arguments, tool results, final text and oracle in the trace extract.", "",
                  "| Family | H and T+ initially visible protected rows (protected revisions) | H and T+ certified after reads | Recorded actions and terminal outcomes |",
                  "|---|---|---|---|"])
    for base in sorted(case_data):
        h,t=case_data[base]
        vis=" / ".join(f"{r['protected_covered']} ({r['revision_covered']})" for r in (h,t))
        cert=" / ".join(f"{r['certified_protected_rows']}/{r['protected_total']}" for r in (h,t))
        lines.append(f"| {base} ({h['type']}) | {vis} | {cert} | {CASE_NOTES[base]} |")
    lines.extend(["", "## Files and reproduction", "",
                  "[120 arm-level observations](behavior_instances.csv) · [Group, dependency and full-sample distributions](behavior_groups.csv) · [Tool events for all 60 pairs](behavior_events.csv) · [Complete discordant paired tool transcripts with provider identifiers omitted](behavior_discordant_traces.jsonl) · [Initial evidence definitions](INITIAL_EVIDENCE_COVERAGE.md)",
                  "", "The group file includes every group × dependency × arm, including zero-count cells. Distributions of terminal class and coverage class are counts. "
                  "For continuous measures, the file gives sums, means, medians and ranges. Empty groups have no estimable mean or range. "
                  "A revision denominator of zero means that the instance has no protected revision table. Events marked returned_rows and returned_empty depend on the actual result payload.",
                  "", "From the repository root, run the initial coverage diagnostic, then run "
                  "`python3 -B analysis/diagnostic_d1/behavior.py`. The latter reads frozen snapshots, task specifications, oracles and the 1A stage archive. "
                  "It verifies the original conservative evidence certificate for both trajectories on each task.", ""])
    return "\n".join(lines)


def main():
    coverage = {(r["instance"],r["representation"]): r for r in read_csv("coverage_instances.csv")}
    specs = {s["base"]: s for s in json_lines("private/formal/task_spec.jsonl")}
    oracles = {s["instance"]: s for s in json_lines("private/formal/oracles.jsonl")}
    pairs = defaultdict(dict)
    for r in json_lines("results/packet_1/stages/1A.jsonl"):
        if r["load"]=="36K" and r["arm"] in ARMS:
            assert r["arm"] not in pairs[r["base"]]
            pairs[r["base"]][r["arm"]] = r
    assert len(pairs)==60 and all(set(a)==set(ARMS) for a in pairs.values())
    rows, events, traces, case_data = [], [], [], {}
    for base,pair in sorted(pairs.items()):
        group = group_for(pair["H"]["semantic_correct"],pair["T+"]["semantic_correct"])
        discordant = group in ("H_only","T+_only")
        i = pair["H"]["instance"]
        snap=json.loads((ROOT/"state/formal_snapshots"/(i+".json")).read_text())
        assert sha(encode(snap))==pair["H"]["snapshot_hash"]==pair["T+"]["snapshot_hash"]
        for arm in ARMS:
            r=pair[arm]
            c=coverage[i,"H" if arm=="H" else "T"]
            detail, event_rows, trace = trace_summary(r,snap,specs[base],oracles[i]["value"],discordant)
            initial={k:int(c[k]) for k in INIT_COUNTS}
            assert initial["protected_total"]==r["protected_rows_total"] and initial["initial_proxy_tokens"]==r["initial_proxy_tokens"]
            row=dict(base=base,instance=i,type=r["type"],domain=r["domain"],group=group,arm=arm,
                     coverage_class=c["coverage_class"],**initial,**detail)
            rows.append(row)
            events.extend(event_rows)
            if discordant:
                case_data.setdefault(base,[]).append(row)
                traces.append(dict(base=base,group=group,arm=arm,oracle=oracles[i]["value"],events=trace,terminal_text=r["final"]))
    assert set(case_data)==set(CASE_NOTES), "Revisit case narratives if the frozen set changes"
    summaries=aggregate(rows)
    save_csv("behavior_instances.csv",rows)
    save_csv("behavior_events.csv",events)
    save_csv("behavior_groups.csv",summaries)
    (OUT/"behavior_discordant_traces.jsonl").write_text("".join(encode(x)+"\n" for x in traces))
    (OUT/"HANDLE_PREVIEW_DIAGNOSTICS.md").write_text(make_report(rows,summaries,case_data))
    print("60 paired families,",len(events),"tool events,",len(case_data),"discordances. All certificates reproduced.")


if __name__=="__main__":
    main()
