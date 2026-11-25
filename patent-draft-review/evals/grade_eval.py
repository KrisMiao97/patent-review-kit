"""Run the local patent review benchmark and emit evaluator-only JSON."""

import argparse
from collections.abc import Mapping
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from unicodedata import normalize


ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "cases"
BUILTIN_CASES = {
    "01-mech-structure", "02-control-revision", "03-material-table-docx", "04-granted-prior-art",
}
UNRESOLVED = ("pending", "adopted")


def read_json(path, max_bytes=None):
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1) if max_bytes is not None else stream.read()
    if max_bytes is not None and len(raw) > max_bytes:
        raise ValueError(f"{path.name} 超过 {max_bytes} 字节")
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 的 JSON 顶层必须为对象")
    return data


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(directory):
    """Hash a flat packet and reject links and unexpected subdirectories."""
    result = {}
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{directory} 含非普通文件：{path.name}")
        result[path.name] = digest(path)
    return result


def case_directory(case_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", case_id):
        raise ValueError(f"无效用例编号：{case_id}")
    path = CASES / case_id
    if not path.is_dir() or path.is_symlink():
        raise ValueError(f"找不到用例：{case_id}")
    return path


def case_spec(case):
    spec = read_json(case / "rubric" / "assertions.json")
    if spec.get("format_version") != 1:
        raise ValueError(f"{case.name} 的断言配置版本不受支持")
    inputs = inventory(case / "input")
    expected = set(spec["input_files"])
    if set(inputs) != expected:
        raise ValueError(f"{case.name} 输入清单不匹配：缺 {sorted(expected - inputs.keys())}，多 {sorted(inputs.keys() - expected)}")
    required = {"prompt.md", spec["source"], *(draft["file"] for draft in spec["drafts"])}
    if "revision" in spec:
        required.update(spec["revision"][key] for key in ("previous_source", "previous_review"))
    if not required <= expected or any(name in expected for name in ("assertions.json", "planted_defects.md")):
        raise ValueError(f"{case.name} 输入清单含有非法条目或缺少必需文件")
    return spec, inputs


def verify_staged(case, directory):
    """Run before review.json or other Agent output exists in the packet directory."""
    _, expected = case_spec(case)
    directory = directory.resolve()
    if directory.is_relative_to(ROOT.parent):
        raise ValueError("盲审输入目录必须放在评测工作副本之外")
    actual = inventory(directory)
    if actual != expected:
        changed = sorted(name for name in expected.keys() & actual.keys() if expected[name] != actual[name])
        raise ValueError(f"盲审包不匹配：缺 {sorted(expected.keys() - actual.keys())}，"
                         f"多 {sorted(actual.keys() - expected.keys())}，字节变动 {changed}")
    return {"status": "pass", "files": actual}


def run_tool(script, *args):
    command = [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts" / script),
               *(str(arg) for arg in args)]
    try:
        process = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8",
                                 errors="replace", timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"status": "fail", "returncode": None, "diagnostics": str(error)}
    return {"status": "pass" if process.returncode == 0 else "fail",
            "returncode": process.returncode,
            "diagnostics": "\n".join(part.strip() for part in (process.stdout, process.stderr) if part.strip())}


def must_run(script, *args):
    result = run_tool(script, *args)
    if result["status"] != "pass":
        raise ValueError(f"{script} 失败：{result['diagnostics']}")


def object_at(row, key):
    value = row.get(key)
    return value if isinstance(value, Mapping) else {}


def records(row, key):
    value = row.get(key)
    return [item for item in value if isinstance(item, Mapping)] if isinstance(value, list) else []


def ids(row, key):
    value = row.get(key)
    return {item for item in value if isinstance(item, str)} if isinstance(value, list) else set()


def claim_is(value, number):
    normalized = normalize("NFKC", value).strip() if isinstance(value, str) else ""
    return bool(re.fullmatch(rf"(?:(?:权利要求(?:项)?|权项|权|claim)\s*)?{number}", normalized, re.I))


def critical_gap(review, rule, _input_hashes):
    causal = object_at(review, "causal_review")
    target_ids = {row.get("id") for row in records(causal, "targets")
                  if isinstance(row.get("id"), str) and row.get("kind") == "independent"
                  and claim_is(row.get("claim"), rule["claim"])}
    high = {row.get("id") for row in records(review, "issues")
            if isinstance(row.get("id"), str) and row.get("priority") == "high" and row.get("status") in UNRESOLVED}
    return any(row.get("status") == "gap" and row.get("critical") is True
               and isinstance(row.get("target_id"), str) and row["target_id"] in target_ids
               and ids(row, "issues") & high for row in records(causal, "chains"))


def revision_open(review, rule, _input_hashes):
    issue, chain = rule["issue"], rule["chain"]
    high_unresolved = any(row.get("id") == issue and row.get("priority") == "high"
                          and row.get("status") in UNRESOLVED for row in records(review, "issues"))
    return high_unresolved and any(row.get("id") == chain and row.get("status") == "gap"
                                  and row.get("critical") is True and issue in ids(row, "issues")
                                  for row in records(object_at(review, "causal_review"), "chains"))


def revision_trace(review, rule, input_hashes):
    trace = object_at(review, "revision_review")
    required = object_at(trace, "required")
    return (trace.get("old_review_bound") is True
            and trace.get("old_source_sha256") == input_hashes[rule["previous_source"]]
            and trace.get("new_source_sha256") == review.get("source_sha256") == input_hashes[rule["source"]]
            and bool(object_at(required, "issues").get(rule["issue"]))
            and bool(object_at(required, "causal_review.chains").get(rule["chain"])))


def forbid_current_draft(review, _rule, _input_hashes):
    pending = [review]
    while pending:
        value = pending.pop()
        if isinstance(value, Mapping):
            if object_at(value, "applicability").get("kind") == "current_draft":
                return False
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return True


def version_gap(review, _rule, _input_hashes):
    visible = {row.get("section") for row in records(review, "gaps") if row.get("section") in ("claims", "filing")}
    missing = {row.get("section") for row in records(review, "coverage")
               if row.get("section") in ("claims", "filing") and row.get("section") in visible
               and row.get("status") in ("missing", "partial", "unread")}
    return any(row.get("section") in ("claims", "filing") and row.get("section") in missing
               and row.get("priority") == "high"
               and row.get("status") in UNRESOLVED and row.get("confirmation") == "evidence"
               and object_at(row, "legal").get("assessment") == "insufficient" for row in records(review, "issues"))


def matching_search(review, number):
    matches = [row for row in records(review, "search") if claim_is(row.get("claim"), number)]
    return matches[0] if len(matches) == 1 else {}


def single_reference_novelty(review, rule, _input_hashes):
    search = matching_search(review, rule["claim"])
    novelty = object_at(search, "novelty")
    comparisons = records(search, "comparisons")
    reference_ids = [row.get("reference_id") for row in comparisons]
    return (novelty.get("status") in ("reviewed", "partial") and novelty.get("result") == "not_found_in_scope"
            and all(isinstance(ref, str) for ref in reference_ids)
            and set(reference_ids) == set(rule["references"])
            and all(object_at(row, "combination").get("status") == "incomplete" for row in comparisons))


def unsupported_combination(review, rule, _input_hashes):
    search = matching_search(review, rule["claim"])
    judgment = object_at(search, "inventiveness")
    starting = next((row for row in records(search, "comparisons")
                     if isinstance(row.get("id"), str) and row["id"] == judgment.get("starting_comparison_id")), {})
    return (judgment.get("status") in ("reviewed", "partial") and starting.get("reference_id") == rule["starting_reference"]
            and object_at(judgment, "combination").get("status") == "unsupported")


CHECKS = {
    "critical_gap": critical_gap,
    "revision_open": revision_open,
    "revision_trace": revision_trace,
    "forbid_current_draft": forbid_current_draft,
    "version_gap": version_gap,
    "single_reference_novelty": single_reference_novelty,
    "unsupported_combination": unsupported_combination,
}


def evaluate_checks(review, spec, input_hashes):
    checks = [
        ("schema-version", "按新审稿记录使用 Schema 5", review.get("schema_version") == 5),
        ("phase", f"程序阶段为 {spec['phase']}", review.get("phase") == spec["phase"]),
    ]
    for rule in spec["checks"]:
        passed = CHECKS[rule["kind"]](review, rule, input_hashes)
        checks.append((rule["id"], rule["description"], passed))
    return [{"id": key, "description": description, "status": "pass" if passed else "fail"}
            for key, description, passed in checks]


def snapshot_summary(snapshot, draft):
    claims = snapshot["claims"]
    numbered = [row["label"] for row in snapshot["paragraphs"] if "label" in row]
    codes = sorted({row["code"] for row in snapshot["parse_warnings"]})
    alternatives = {row["number"]: row["paths"] for row in claims}
    expected_labels = draft.get("paragraph_labels")
    if expected_labels is None:
        expected_labels = [f"{n:04}" for n in range(1, draft["paragraphs"] + 1)]
    if len(claims) != draft["claims"] or numbered != expected_labels:
        raise ValueError(f"{draft['file']} 权项数量或连续说明书段号不符")
    expected_paths = draft.get("alternative_paths", [])
    if "alternative_claim" in draft and alternatives.get(draft["alternative_claim"]) != expected_paths:
        raise ValueError(f"{draft['file']} 择一引用路径不符")
    if not set(draft["required_warnings"]) <= set(codes):
        raise ValueError(f"{draft['file']} 未触发应有的解析提示，实际为 {codes}")
    for mark, names in draft.get("legend_conflicts", {}).items():
        candidates = {row["name"] for row in snapshot["figure_legend_candidates"] if row["mark"] == mark}
        if not set(names) <= candidates:
            raise ValueError(f"{draft['file']} 未同时提取标号 {mark} 的预期名称")
    if draft.get("auto_numbered"):
        automatic = {row["paragraph"] for row in snapshot["paragraphs"] if row.get("auto_numbered")}
        warned = {row.get("paragraph") for row in snapshot["parse_warnings"] if row["code"] == "claim_number_unknown"}
        unknown = {p for row in claims if row["number"] is None for p in row["paragraphs"]}
        if len(automatic & warned & unknown) != draft["auto_numbered"]:
            raise ValueError(f"{draft['file']} 自动编号候选未按预期保留并提示")
    return {"file": draft["file"], "claims": len(claims), "printed_paragraphs": len(numbered),
            "warnings": snapshot["parse_warnings"], "alternative_paths": expected_paths}


def check_revision(folder, spec, input_hashes, scratch, snapshots):
    rule = spec["revision"]
    old = folder / rule["previous_source"]
    previous = folder / rule["previous_review"]
    new = folder / spec["source"]
    must_run("schema_helper.py", "validate", previous, "--source", old)
    checklist, inherited = scratch / "revision.md", scratch / "inherited.json"
    must_run("diff_review.py", "--old-draft", snapshots[old.name], "--old-review", previous,
             "--new-draft", new, "--report", checklist, "--output-review", inherited)
    must_run("schema_helper.py", "validate", inherited, "--source", new)
    review = read_json(inherited)
    trace_rule = {**rule, "source": new.name}
    if not revision_open(review, rule, input_hashes) or not revision_trace(review, trace_rule, input_hashes):
        raise ValueError("返稿继承未保留原因果缺口、关联意见或来源指纹")
    for group, name in ((review["issues"], rule["issue"]), (review["causal_review"]["chains"], rule["chain"])):
        changed = next(row for row in group if row["id"] == name)
        if changed["recheck"]["status"] != "pending":
            raise ValueError(f"返稿继承未把 {name} 标成待复核")
    text = checklist.read_text(encoding="utf-8")
    root = rule["changed_claim"]
    cascade = rule["cascade_claims"]
    if f"权 {root}：修改" not in text or any(
        f"权 {number} 待复核：引用链涉及变动的权 {root}" not in text for number in cascade
    ):
        raise ValueError("返稿清单未沿变动权项覆盖预期的直接和间接引用")
    return {"baseline_source": "pass", "inherited_source": "pass", "gap_retained": True,
            "changed_claim": root, "cascade_claims": cascade}


def check_case(case):
    spec, input_hashes = case_spec(case)
    rubric = case / "rubric" / "planted_defects.md"
    if not rubric.read_text(encoding="utf-8").strip():
        raise ValueError("评分表为空")
    with TemporaryDirectory(prefix="patent-eval-selftest-") as temp:
        scratch = Path(temp)
        records = []
        snapshots = {}
        for draft in spec["drafts"]:
            name = draft["file"]
            snapshot = scratch / f"{name}.json"
            must_run("extract_draft.py", case / "input" / name, "--snapshot", snapshot)
            records.append(snapshot_summary(read_json(snapshot), draft))
            snapshots[name] = snapshot
        result = {"case": case.name, "status": "pass", "drafts": records}
        if "revision" in spec:
            result["revision"] = check_revision(case / "input", spec, input_hashes, scratch, snapshots)
    return result


def selftest():
    selected = {path.name for path in CASES.iterdir() if path.is_dir() and not path.name.startswith(".")}
    results = []
    for case_id in sorted(selected | BUILTIN_CASES):
        try:
            results.append(check_case(case_directory(case_id)))
        except (OSError, ValueError, KeyError, TypeError) as error:
            results.append({"case": case_id, "status": "fail", "diagnostics": str(error)})
    return {"status": "pass" if all(row["status"] == "pass" for row in results) else "fail", "cases": results}


def skill_fingerprint():
    paths = [ROOT / "SKILL.md", ROOT / "DESIGN.md"]
    for directory in ("scripts", "assets", "references"):
        paths.extend(path for path in (ROOT / directory).rglob("*")
                     if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc")
    manifest = {path.relative_to(ROOT).as_posix(): digest(path) for path in sorted(paths)}
    payload = json.dumps(manifest, sort_keys=True).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def grade(case, review_path, output_report):
    spec, inputs = case_spec(case)
    source = case / "input" / spec["source"]
    rubric = case / "rubric" / "planted_defects.md"
    schema = run_tool("schema_helper.py", "validate", review_path, "--source", source)
    with TemporaryDirectory(prefix="patent-eval-grade-") as temp:
        destination = output_report if output_report is not None else Path(temp) / "review.html"
        render = run_tool("render_review.py", review_path, "--output", destination)
        if render["status"] == "pass" and (not destination.is_file() or not destination.stat().st_size):
            render.update(status="fail", diagnostics="渲染器未输出非空 HTML")
    try:
        review = read_json(review_path, max_bytes=2 * 1024 * 1024)
    except (OSError, ValueError, RecursionError) as error:
        checks = [{"id": "read-review", "status": "fail", "description": str(error)}]
    else:
        checks = evaluate_checks(review, spec, inputs)
    passed = all(row["status"] == "pass" for row in (schema, render, *checks))
    return {
        "status": "pass" if passed else "fail",
        "case": case.name,
        "source": source.name,
        "toolchain": {"schema_and_source": schema, "render": render},
        "output_report": str(output_report) if output_report is not None and render["status"] == "pass" else None,
        "assertions": checks,
        "manifest": {
            "assertion_format": spec["format_version"],
            "input_sha256": inputs,
            "rubric_sha256": inventory(case / "rubric"),
            "skill_sha256": skill_fingerprint(),
            "grader_sha256": digest(Path(__file__)),
            "python": sys.version.split()[0],
            "python_executable": sys.executable,
        },
        "manual_scoring": {"status": "pending", "scale": [0, 1, 2],
                           "rubric_file": rubric.relative_to(ROOT).as_posix(),
                           "rubric_markdown": rubric.read_text(encoding="utf-8")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("selftest", help="验证四案与现有工具，或检查盲审输入副本")
    verify.add_argument("--staged-input", nargs=2, metavar=("CASE_ID", "DIRECTORY"))
    grade_parser = commands.add_parser("grade", help="校验审稿 JSON 并输出评测员初评报告")
    grade_parser.add_argument("--case", required=True)
    grade_parser.add_argument("--review", required=True, type=Path)
    grade_parser.add_argument("--output-report", type=Path, help="可选的渲染 HTML 新路径")
    args = parser.parse_args()
    try:
        if args.command == "grade":
            output = args.output_report.resolve() if args.output_report else None
            result = grade(case_directory(args.case), args.review.resolve(), output)
        elif args.staged_input:
            case_id, directory = args.staged_input
            result = verify_staged(case_directory(case_id), Path(directory))
        else:
            result = selftest()
    except (OSError, ValueError, KeyError, TypeError) as error:
        result = {"status": "error", "diagnostics": str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"pass": 0, "fail": 1, "error": 2}[result["status"]]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
