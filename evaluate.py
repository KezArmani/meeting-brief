"""Run and review the five-meeting benchmark through the FastAPI endpoints."""

import argparse
import csv
import json
import re
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import httpx

SAMPLES = Path(__file__).resolve().parent / "samples"
ITEM_FIELDS = (
    "mode", "meeting", "generated_id", "reference_match", "owner_correct",
    "deadline_correct", "notes",
)
SUMMARY_FIELDS = ("mode", "meeting", "factuality_0_to_2", "coverage_0_to_2", "notes")


@dataclass(frozen=True)
class Case:
    filename: str
    script: str
    reference: dict

    @property
    def name(self) -> str:
        return Path(self.filename).stem


def load_cases() -> list[Case]:
    references = json.loads((SAMPLES / "meeting-minutes.json").read_text(encoding="utf-8-sig"))
    text = (SAMPLES / "meeting-transcripts.md").read_text(encoding="utf-8")
    scripts = {}
    for section in re.split(r"(?m)^## ", text)[1:]:
        match = re.search(r"(?m)^`([^\n`]+\.mp3)`[ \t]*$", section)
        if match:
            scripts[match[1]] = section[match.end():].strip()
    if len(references) < 5 or set(references) != set(scripts):
        raise ValueError("Provide at least five reference meetings with matching script filenames.")
    return [Case(name, scripts[name], references[name]) for name in sorted(references)]


def modes(mode: str) -> tuple[str, ...]:
    return ("transcript", "audio") if mode == "both" else (mode,)


def run_path(folder: Path, mode: str, case: Case) -> Path:
    return folder / mode / f"{case.name}.json"


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def request(client: httpx.Client, method: str, endpoint: str, **kwargs) -> dict:
    response = client.request(method, endpoint, **kwargs)
    if response.is_error:
        raise ValueError(f"{method} {endpoint} returned HTTP {response.status_code}: {response.text}")
    return response.json()


def run_case(
    client: httpx.Client, folder: Path, mode: str, case: Case, timeout: int, retry_failed: bool
) -> None:
    path = run_path(folder, mode, case)
    saved = load_json(path) if path.exists() else {}
    if "brief" in saved:
        print(f"{mode:10} {case.name}: already captured", flush=True)
        return
    if saved and saved["api_url"] != str(client.base_url):
        raise ValueError(f"{path} belongs to a different API URL. Use another --out folder.")
    if saved and retry_failed:
        last_id = UUID(saved["meeting_id"])
        if request(client, "GET", f"/meetings/{last_id}/status")["status"] == "failed":
            saved = {}
    if not saved:
        title = case.reference["title"]
        if mode == "transcript":
            submitted = request(client, "POST", "/meetings/transcript", json={
                "title": title, "transcript": case.script,
            })
        else:
            with (SAMPLES / "audio" / case.filename).open("rb") as audio:
                submitted = request(client, "POST", "/meetings/media", data={"title": title},
                                    files={"file": (case.filename, audio, "audio/mpeg")})
        saved = {"meeting_id": submitted["meeting_id"], "api_url": str(client.base_url)}
        save_json(path, saved)

    meeting_id = UUID(saved["meeting_id"])
    endpoint = f"/meetings/{meeting_id}"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = request(client, "GET", endpoint + "/status")
        if state["status"] == "completed":
            saved["brief"] = request(client, "GET", endpoint)
            save_json(path, saved)
            print(f"{mode:10} {case.name}: completed ({meeting_id})", flush=True)
            return
        if state["status"] == "failed":
            raise ValueError(f"{mode}/{case.name} failed: {state.get('error_message')}")
        time.sleep(2)
    raise ValueError(f"{mode}/{case.name} still processing. Rerun to resume meeting {meeting_id}.")


def items(brief: dict) -> dict[str, str | dict]:
    rows = {f"D{i}": item for i, item in enumerate(brief["decisions"], 1)}
    rows.update({f"A{i}": item for i, item in enumerate(brief["action_items"], 1)})
    return rows


def format_item(item: str | dict) -> str:
    if isinstance(item, str):
        return item
    return f'{item["task"]} (owner: {item["owner"] or "Unassigned"}; deadline: {item["due"] or "Not stated"})'


def completed_runs(folder: Path, mode: str, cases: list[Case]) -> dict:
    output = {}
    for selected in modes(mode):
        for case in cases:
            path = run_path(folder, selected, case)
            brief = load_json(path).get("brief") if path.exists() else None
            if brief is None:
                raise ValueError(f"Missing completed run: {selected}/{case.name}. Run it first.")
            output[selected, case.name] = (case, brief)
    return output


def write_csv(path: Path, fields: tuple[str, ...], rows: list[dict]) -> None:
    with path.open("x", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def prepare(folder: Path, runs: dict) -> None:
    targets = [folder / name for name in ("review_packet.md", "items_to_review.csv", "summaries_to_review.csv")]
    if any(path.exists() for path in targets):
        raise ValueError("Review files already exist. Keep them or use a new review folder per run.")
    packet = ["# Meeting quality review", "",
              "Use the source script and recording when reviewing. Match by meaning using STEP_6.md.", ""]
    item_rows = []
    summary_rows = []
    for (mode, name), (case, brief) in runs.items():
        packet += [f"## {case.reference['title']} — {mode}", "", f"Case ID: `{name}`", "",
                   f"Reference summary: {case.reference['summary']}", "",
                   f"Generated summary: {brief['summary']}", "", "### Reference items", ""]
        packet.extend(f"- **{key}** {format_item(item)}" for key, item in items(case.reference).items())
        packet += ["", "### Generated items", ""]
        for key, item in items(brief).items():
            packet.append(f"- **G{key}** {format_item(item)}")
            item_rows.append({"mode": mode, "meeting": name, "generated_id": f"G{key}"})
        packet += ["", "### Source script", "", case.script, ""]
        if mode == "audio":
            packet += ["### Whisper transcript", "", brief["transcript"], ""]
        summary_rows.append({"mode": mode, "meeting": name})
    targets[0].write_text("\n".join(packet), encoding="utf-8")
    write_csv(targets[1], ITEM_FIELDS, item_rows)
    write_csv(targets[2], SUMMARY_FIELDS, summary_rows)
    print(f"Created review packet and two CSVs in {folder}.")


def review_rows(path: Path, keys: tuple[str, ...], expected: set[tuple]) -> dict:
    with path.open(newline="", encoding="utf-8-sig") as file:
        rows = {}
        for row in csv.DictReader(file):
            key = tuple(row[column] for column in keys)
            if key in rows:
                raise ValueError(f"Duplicate review row in {path.name}: {key}")
            rows[key] = row
    if set(rows) != expected:
        raise ValueError(f"The rows in {path.name} do not match the runs. Keep all ID columns intact.")
    return rows


def value(row: dict, field: str, allowed: tuple[str, ...], label: str) -> str:
    answer = row[field].strip().lower()
    if answer not in allowed:
        raise ValueError(f"{label} needs {field} set to {' / '.join(allowed)}.")
    return answer


def percentage(numerator: int, denominator: int) -> str:
    return f"{numerator / denominator:.1%}" if denominator else "N/A"


def measures(matched: int, generated: int, reference: int) -> str:
    return " | ".join((
        percentage(matched, generated),
        percentage(matched, reference),
        percentage(2 * matched, generated + reference),
    ))


def report(folder: Path, runs: dict) -> None:
    expected = {(*key, f"G{item}") for key, (_, brief) in runs.items() for item in items(brief)}
    reviews = review_rows(folder / "items_to_review.csv", ("mode", "meeting", "generated_id"), expected)
    summaries = review_rows(folder / "summaries_to_review.csv", ("mode", "meeting"), set(runs))
    totals = defaultdict(lambda: defaultdict(int))
    meeting_lines = []
    notes = []

    for key, (case, brief) in runs.items():
        mode, name = key
        label = f"{mode}/{name}"
        summary = summaries[key]
        scores = [
            int(value(summary, field, ("0", "1", "2"), label))
            for field in ("factuality_0_to_2", "coverage_0_to_2")
        ]
        counts = totals[mode]
        counts["meetings"] += 1
        counts["factuality"] += scores[0]
        counts["coverage"] += scores[1]
        if summary["notes"].strip():
            notes.append(f"- {label} summary — {summary['notes'].strip()}")
        references = items(case.reference)
        generated = items(brief)
        matched = set()
        owners = deadlines = 0
        for item_id, item in generated.items():
            prefix = item_id[0]
            row = reviews[(*key, "G" + item_id)]
            target = row["reference_match"].strip().upper()
            if target in ("EXTRA", "DUPLICATE"):
                counts[f"{prefix}_{target.lower()}"] += 1
                notes.append(f"- {label} G{item_id} {target.lower()} — "
                             f"{row['notes'].strip() or format_item(item)}")
                continue
            item_label = f"{label} G{item_id}"
            if target not in references or target[0] != prefix or target in matched:
                raise ValueError(f"{item_label} needs an unused {prefix} reference ID, extra or duplicate.")
            matched.add(target)
            if prefix == "A":
                owner = value(row, "owner_correct", ("yes", "no"), item_label)
                due = value(row, "deadline_correct", ("yes", "no"), item_label)
                owners += owner == "yes"
                deadlines += due == "yes"
                if owner == "no" or due == "no":
                    notes.append(f"- {item_label} owner or deadline mismatch — "
                                 f"expected {format_item(references[target])} "
                                 f"Generated: {format_item(item)}")
            if row["notes"].strip():
                notes.append(f"- {item_label} — {row['notes'].strip()}")

        local = {}
        for prefix in ("D", "A"):
            reference_ids = {item for item in references if item.startswith(prefix)}
            found = len(reference_ids & matched)
            counts[f"{prefix}_ref"] += len(reference_ids)
            counts[f"{prefix}_gen"] += sum(item.startswith(prefix) for item in generated)
            counts[f"{prefix}_match"] += found
            local[prefix] = (found, len(reference_ids))
            for item_id in sorted(reference_ids - matched):
                notes.append(f"- {label} missed {item_id} — {format_item(references[item_id])}")
        counts["owners"] += owners
        counts["deadlines"] += deadlines
        meeting_lines.append(f"| {mode} | {name} | {local['D'][0]}/{local['D'][1]} | "
                             f"{local['A'][0]}/{local['A'][1]} | {owners}/{local['A'][0]} | "
                             f"{deadlines}/{local['A'][0]} | {scores[0]}/2 | {scores[1]}/2 |")

    lines = ["# Meeting Brief quality evaluation", "",
             "Scores use human review of generated outputs against the source and reference. "
             "Item metrics are pooled across meetings. Owner and deadline accuracy use matched actions.", "",
             "| Input path | Meetings | Item | Precision | Recall | F1 | Unsupported | Duplicates |",
             "|---|---:|---|---:|---:|---:|---:|---:|"]
    for mode, c in totals.items():
        for prefix, term in (("D", "Decisions"), ("A", "Actions")):
            lines.append(f"| {mode} | {c['meetings']} | {term} | "
                         f"{measures(c[f'{prefix}_match'], c[f'{prefix}_gen'], c[f'{prefix}_ref'])} | "
                         f"{c[f'{prefix}_extra']} | {c[f'{prefix}_duplicate']} |")
    lines += ["", "| Input path | Owner accuracy | Deadline accuracy | Avg summary factuality | Avg summary coverage |",
              "|---|---:|---:|---:|---:|"]
    for mode, c in totals.items():
        lines.append(f"| {mode} | {percentage(c['owners'], c['A_match'])} | "
                     f"{percentage(c['deadlines'], c['A_match'])} | "
                     f"{c['factuality'] / c['meetings']:.2f}/2 | {c['coverage'] / c['meetings']:.2f}/2 |")
    lines += ["", "## Per-meeting results", "",
              "| Path | Meeting | Decisions found | Actions found | Owners correct | Deadlines correct | Summary factuality | Summary coverage |",
              "|---|---|---:|---:|---:|---:|---:|---:|", *meeting_lines,
              "", "## Review notes", "", *(notes or ["No errors or reviewer notes recorded."]), "",
              "The corpus contains five short synthetic meetings. Findings describe these runs and inputs.", ""]
    output = folder / "evaluation_report.md"
    output.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {output}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "prepare", "report"))
    parser.add_argument("--mode", choices=("both", "transcript", "audio"), default="both")
    parser.add_argument("--out", type=Path, default=Path("evaluation_results"))
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=int, default=240, help="Seconds to wait per meeting")
    parser.add_argument("--retry-failed", action="store_true", help="Resubmit terminally failed cases")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    try:
        cases = load_cases()
        if args.command == "run":
            incomplete = 0
            with httpx.Client(base_url=args.api, timeout=60) as client:
                request(client, "GET", "/health")
                for mode in modes(args.mode):
                    for case in cases:
                        try:
                            run_case(client, args.out, mode, case, args.timeout, args.retry_failed)
                        except (OSError, ValueError, httpx.HTTPError) as error:
                            print(f"{mode}/{case.name}: {error}", file=sys.stderr)
                            incomplete += 1
            if incomplete:
                print(f"{incomplete} runs are incomplete. Resolve the errors before preparing the review.",
                      file=sys.stderr)
                return 1
        else:
            runs = completed_runs(args.out, args.mode, cases)
            if args.command == "prepare":
                prepare(args.out, runs)
            else:
                report(args.out, runs)
    except (OSError, ValueError, KeyError, httpx.HTTPError) as error:
        print(f"Evaluation stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
