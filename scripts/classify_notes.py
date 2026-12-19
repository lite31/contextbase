"""Classify station_notes in MiniPG with TypeSafe System One (jev).

Usage: task demo (offline) or task data:classify-notes (live with --check).

With --offline, writes CSV rows from config/hand-labels.json using its policy
thresholds to stdout (for `task data:seed-pg` without TYPESAFE_API_KEY).

Otherwise, reads station_notes from MiniPG via the readonly role, resolves station
names from stations.parquet, sends one System One request per note with four Noul
questions using the model and thresholds in config/hand-labels.json, archives exact
request and response JSON under JEV_REQUESTS_DIR, and writes NOTE_LABELS_CSV for
`task data:load-note-labels`. Varlock supplies the paths and TYPESAFE_API_KEY.
With --check, compares settled verdicts against config/hand-labels.json before
replacing the CSV. Contradictions exit 1. Unsettled verdicts do not fail the check.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterable
from typing import Any, NamedTuple, TextIO

# Teacher: each noul question scores a separate yes/no claim about the same
# station note. The scores need not sum to one. Note 4 supports two labels.
# Checklist: give each new label an expected verdict for every note in
# config/hand-labels.json. Update config/semantic-input.json, the note_labels
# table description in exec/01-pg-seed.sql, and the checks in exec/check-evidence.sql.
QUESTIONS: dict[str, dict] = {
    "track_closure": {
        "type": "noul",
        "instructions": "Does `note` report that tracks, platforms, or a rail tunnel at `station` were closed?",
        "criteria": {
            "true": "One or more tracks, platforms, or rail tunnels at `station` were closed or out of service for some time.",
            "false": "The note reports no track closure at `station`, or the closure was only planned, cancelled, or happened at another station.",
        },
    },
    "labor_disruption": {
        "type": "noul",
        "instructions": "Does `note` report a strike, walkout, or labor disruption that occurred at `station`?",
        "criteria": {
            "true": "A strike, walkout, picket, or work stoppage actually took place at `station`.",
            "false": "No labor disruption took place, or a planned walkout was called off or cancelled before happening.",
        },
    },
    "severe_weather": {
        "type": "noul",
        "instructions": "Does `note` report severe weather disrupting rail operations at `station`?",
        "criteria": {
            "true": "Gale winds, freezing rain, ice, heavy snow, or a storm disrupted train operations at `station`.",
            "false": "Weather was normal, or severe weather did not disrupt train operations at `station`.",
        },
    },
    "staffing_shortage": {
        "type": "noul",
        "instructions": "Does `note` report a staffing shortage on a shift at `station`?",
        "criteria": {
            "true": "Absent or missing train drivers, conductors, or dispatchers left a shift short-staffed at `station`.",
            "false": "Shifts were staffed normally or no staffing shortage is reported at `station`.",
        },
    },
}

API_URL = "https://api.typesafe.ai/v1/systemone"
LAB = pathlib.Path(__file__).resolve().parent.parent
HAND_LABELS = LAB / "config/hand-labels.json"
NOTES_SQL = """
SELECT note_id, station_code, noted_on, body
FROM station_notes
ORDER BY note_id
"""


class Config(NamedTuple):
    pg_store: pathlib.Path
    pg_database: str
    requests_dir: pathlib.Path
    labels_csv: pathlib.Path
    nl_railway_dir: pathlib.Path


def runtime_config() -> Config:
    return Config(
        pg_store=LAB / os.environ["PG_STORE"],
        pg_database=os.environ["PG_DATABASE"],
        requests_dir=LAB / os.environ["JEV_REQUESTS_DIR"],
        labels_csv=LAB / os.environ["NOTE_LABELS_CSV"],
        nl_railway_dir=LAB / os.environ["NL_RAILWAY_DIR"],
    )


# Both thresholds belong to the unsettled band in offline and live runs.
def verdict(probability: float, yes_above: float, no_below: float) -> str:
    if probability > yes_above:
        return "yes"
    if probability < no_below:
        return "no"
    return "unsettled"


# Return {station_code: station_name} from stations.parquet by calling the DuckDB CLI.
# Passing the path through STATIONS_PARQUET avoids SQL string escaping and any Python Parquet dependency.
def load_stations(parquet_path: pathlib.Path) -> dict[str, str]:
    result = subprocess.run(
        [
            "duckdb",
            "-csv",
            "-noheader",
            "-c",
            "SELECT code, name_long FROM read_parquet(getenv('STATIONS_PARQUET'))",
        ],
        env={**os.environ, "STATIONS_PARQUET": str(parquet_path)},
        text=True,
        capture_output=True,
    )
    if result.returncode:
        raise RuntimeError(
            f"Cannot read stations from {parquet_path}. Run task data:download.\n{result.stderr.strip()}"
        )
    return {code: name for code, name in csv.reader(io.StringIO(result.stdout))}


# Execute one read-only SQL query against MiniPG and return CSV text with a header row.
# Sets ROLE readonly explicitly because `minipg exec` connects as the database superuser.
def query_readonly_csv(pgdb: pathlib.Path, query: str, database: str) -> str:
    result = subprocess.run(
        [
            "minipg",
            "exec",
            str(pgdb),
            "-d",
            database,
            "--",
            "psql",
            "-Xq",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            "SET ROLE readonly",
            "-c",
            f"COPY ({query}) TO STDOUT WITH (FORMAT CSV, HEADER true)",
        ],
        text=True,
        capture_output=True,
    )
    if result.returncode:
        raise RuntimeError(
            f"Cannot read from MiniPG ({pgdb}). Seed with task data:seed-pg.\n{result.stderr.strip()}"
        )
    return result.stdout


# Return the response bytes for the request archive. Retry only rate limits
# (429) and overloads (529), up to four times. Other HTTP errors fail immediately.
def ask(body: bytes, key: str) -> bytes:
    req = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "contextbase-classify-notes",
        },
    )
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 529) or attempt == 4:
                raise RuntimeError(
                    f"TypeSafe answered {e.code}: {e.read().decode()[:500]}"
                ) from None
            time.sleep(float(e.headers.get("retry-after") or 2**attempt))
    raise AssertionError("unreachable")


# Checklist: keep column order aligned with note_labels_csv in exec/02-pg-load-note-labels.sql.
CSV_HEADER = ("note_id", "label", "probability", "verdict")


LabelRow = tuple[int, str, float, str]


def _label_row(
    note_id: int, label: str, probability: float, yes_above: float, no_below: float
) -> LabelRow:
    return note_id, label, probability, verdict(probability, yes_above, no_below)


def write_labels_csv(stream: TextIO, rows: Iterable[LabelRow]) -> None:
    """Write note label rows as Unix-newline CSV with the shared loader header."""
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    writer.writerows(rows)


def parse_response_rows(
    note_id: int, raw: bytes, yes_above: float, no_below: float
) -> list[LabelRow]:
    """Parse one System One response into (note_id, label, probability, verdict) rows."""
    answers = json.loads(raw)["answers"]
    return [
        _label_row(note_id, label, answers[label]["noul"], yes_above, no_below)
        for label in QUESTIONS
    ]


def write_offline_csv(fixture: dict[str, Any]) -> None:
    """Stream deterministic fixture verdicts as CSV to stdout for `task data:seed-pg`."""
    policy = fixture["policy"]
    yes_above: float = policy["yes_above"]
    no_below: float = policy["no_below"]
    write_labels_csv(
        sys.stdout,
        (
            _label_row(row["note_id"], row["label"], row["probability"], yes_above, no_below)
            for row in fixture["labels"]
        ),
    )


def classify_live(cfg: Config, fixture: dict[str, Any], key: str) -> tuple[list[LabelRow], int]:
    """Fetch notes as readonly, score them with System One, and archive the request and response."""
    policy = fixture["policy"]
    model: str = policy["model"]
    yes_above: float = policy["yes_above"]
    no_below: float = policy["no_below"]
    stations = load_stations(cfg.nl_railway_dir / "stations.parquet")

    cfg.requests_dir.mkdir(parents=True, exist_ok=True)

    notes = list(
        csv.DictReader(io.StringIO(query_readonly_csv(cfg.pg_store, NOTES_SQL, cfg.pg_database)))
    )
    rows: list[LabelRow] = []
    for note in notes:
        note_id = int(note["note_id"])
        payload = {
            "model": model,
            "state": {
                "note": note["body"],
                "station": stations[note["station_code"]],
                "date": note["noted_on"],
            },
            "questions": QUESTIONS,
        }
        body = json.dumps(payload, indent=2).encode()
        (cfg.requests_dir / f"note-{note_id:02d}.request.json").write_bytes(body)
        raw = ask(body, key)
        (cfg.requests_dir / f"note-{note_id:02d}.response.json").write_bytes(raw)
        rows.extend(parse_response_rows(note_id, raw, yes_above, no_below))
    return rows, len(notes)


def publish_labels(path: pathlib.Path, rows: list[LabelRow]) -> None:
    """Keep the previous CSV available until the replacement is complete."""
    part = path.with_suffix(path.suffix + ".part")
    with open(part, "w", newline="") as f:
        write_labels_csv(f, rows)
    os.replace(part, path)


def format_check_report(
    rows: list[LabelRow],
    hand: dict[tuple[int, str], str],
    note_count: int,
) -> tuple[list[str], bool]:
    """Compare live rows against hand-labeled expectations and return (lines, all_settled_agree)."""
    agree = dict.fromkeys(QUESTIONS, 0)
    wrong: list[tuple[int, str, float, str]] = []
    unsettled: list[tuple[int, str, float, str]] = []
    for note_id, label, probability, v in rows:
        expected = hand[(note_id, label)]
        # A live abstention counts as neither agreement nor disagreement.
        # If only the reference is unsettled, either settled answer counts as agreement.
        if v == "unsettled":
            unsettled.append((note_id, label, probability, expected))
        elif expected == "unsettled" or v == expected:
            agree[label] += 1
        else:
            wrong.append((note_id, label, probability, expected))
    lines = [f"{label}: {n} of {note_count} agree" for label, n in agree.items()]
    lines.extend(
        f"disagree: note {note_id} {label} {probability:.3f}, expected {expected}"
        for note_id, label, probability, expected in wrong
    )
    lines.extend(
        f"unsettled: note {note_id} {label} {probability:.3f}, expected {expected}"
        for note_id, label, probability, expected in unsettled
    )
    return lines, not wrong


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Classify station_notes with TypeSafe System One or emit offline fixture CSV."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline",
        action="store_true",
        help="Write config/hand-labels.json verdicts as CSV to stdout without API calls.",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="Compare live settled verdicts against config/hand-labels.json and exit 1 on mismatch.",
    )
    ns = parser.parse_args()
    fixture = json.loads(HAND_LABELS.read_text())

    if ns.offline:
        write_offline_csv(fixture)
        return

    try:
        key = os.environ["TYPESAFE_API_KEY"]
        cfg = runtime_config()
    except KeyError as e:
        sys.exit(f"Missing {e.args[0]}. Run task data:classify-notes with Varlock.")

    cfg.labels_csv.parent.mkdir(parents=True, exist_ok=True)
    try:
        rows, note_count = classify_live(cfg, fixture, key)
    except RuntimeError as e:
        sys.exit(f"classify_notes.py: {e}")

    lines, ok = [], True
    if ns.check:
        hand = {(row["note_id"], row["label"]): row["expected"] for row in fixture["labels"]}
        lines, ok = format_check_report(rows, hand, note_count)

    if ok:
        publish_labels(cfg.labels_csv, rows)
        print(f"wrote {len(rows)} rows to {cfg.labels_csv}, requests in {cfg.requests_dir}")
    if ns.check:
        print(*lines, sep="\n")
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
