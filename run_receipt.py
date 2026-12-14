"""Record and independently verify the files a long-running job handed back."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile

MAX_RECEIPT_BYTES = 2_000_000

STATES = ("running", "blocked", "done", "failed")
HEX = re.compile(r"[0-9a-f]{64}")
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")

def relative(root, value):
    p = PurePosixPath(value)
    if not p.parts or p.is_absolute() or "\\" in value or ".." in p.parts or any(
        ord(ch) < 32 for ch in value
    ) or p.as_posix() != value or ":" in value:
        raise ValueError(f"invalid artifact path: {value!r}")
    current = root
    for part in p.parts:
        current /= part
        if current.is_symlink():
            raise ValueError(f"symlink not allowed: {value!r}")
    if not current.is_file() or not current.resolve(strict=True).is_relative_to(root):
        raise ValueError(f"not a regular file under root: {value!r}")
    return current

def fingerprint(root, value):
    path = relative(root, value)
    with path.open("rb") as f:
        start = os.fstat(f.fileno())
        h = hashlib.file_digest(f, "sha256").hexdigest()
        end = os.fstat(f.fileno())
    if (start.st_mtime_ns, start.st_ctime_ns, start.st_size) != (
        end.st_mtime_ns, end.st_ctime_ns, end.st_size
    ):
        raise ValueError(f"artifact changed while hashing: {value!r}")
    return {"path": value, "bytes": end.st_size, "sha256": h}

def utc_time(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", value
    ):
        raise ValueError("expected an ISO UTC timestamp ending in Z")
    return datetime.fromisoformat(value[:-1] + "+00:00")

def observation(record, observed, max_age):
    delta = (observed - utc_time(record["recorded_at"])).total_seconds()
    if delta < 0:
        label = "clock_ahead"
    elif record["state"] in ("done", "failed"):
        label = "terminal_claim"
    elif max_age is None:
        label = "unassessed_claim"
    elif delta <= max_age:
        label = "recent_claim"
    else:
        label = "stale_claim"
    return {"observation": label, "age_seconds": delta, "live_status": "unknown"}

def validate(r):
    if not isinstance(r, dict) or type(r.get("schema")) is not int or r["schema"] != 1:
        raise ValueError("unsupported receipt schema")
    if not isinstance(r.get("run"), str) or not RUN_ID.fullmatch(r["run"]):
        raise ValueError("invalid run ID")
    if not isinstance(r.get("state"), str) or r["state"] not in STATES:
        raise ValueError("invalid run state")
    if not isinstance(r.get("note"), str) or len(r["note"]) > 1000:
        raise ValueError("note must be text of at most 1,000 characters")
    utc_time(r.get("recorded_at"))
    rows = r.get("artifacts")
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError("expected at most 1,000 artifacts")
    paths = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"path", "bytes", "sha256"}:
            raise ValueError("invalid artifact entry")
        name, size, digest = row["path"], row["bytes"], row["sha256"]
        if not isinstance(name, str) or name in paths or type(size) is not int or size < 0:
            raise ValueError("invalid path, size, or duplicate artifact")
        if not isinstance(digest, str) or not HEX.fullmatch(digest):
            raise ValueError("invalid SHA-256")
        paths.add(name)

def write_once(path, receipt):
    data = (json.dumps(receipt, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if len(data) > MAX_RECEIPT_BYTES:
        raise ValueError("receipt exceeds 2 MB; record fewer artifacts per receipt")
    fd, temp = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # Atomic publication without replacing a previous receipt.
        os.link(temp, path)
    finally:
        os.unlink(temp)

def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    rec = sub.add_parser("record")
    rec.add_argument("--root", type=Path, required=True)
    rec.add_argument("--out", type=Path, required=True)
    rec.add_argument("--run", required=True)
    rec.add_argument("--state", choices=STATES, required=True)
    rec.add_argument("--note", default="")
    rec.add_argument("paths", nargs="*")
    for action in ("verify", "status"):
        command = sub.add_parser(action)
        command.add_argument("receipt", type=Path)
        command.add_argument("--expect-run", help="refuse receipts from a different run ID")
        if action == "verify":
            command.add_argument("--root", type=Path, required=True)
        else:
            command.add_argument("--max-age", type=int, help="seconds until a nonterminal claim is stale")
            command.add_argument("--as-of", help="UTC time for deterministic replay")
    args = cli.parse_args(argv)
    try:
        if args.action == "record":
            r = {
                "schema": 1, "run": args.run, "state": args.state, "note": args.note,
                "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                "artifacts": [],
            }
            validate(r)
            root = args.root.resolve(strict=True)
            if not root.is_dir():
                raise ValueError("root must be a directory")
            if len(set(args.paths)) != len(args.paths) or len(args.paths) > 1000:
                raise ValueError("artifact list must contain at most 1,000 unique paths")
            r["artifacts"] = [fingerprint(root, p) for p in args.paths]
            write_once(args.out, r)
            print(f"Recorded {len(args.paths)} artifact(s).")
            return 0
        with args.receipt.open("rb") as f:
            data = f.read(MAX_RECEIPT_BYTES + 1)
        if len(data) > MAX_RECEIPT_BYTES:
            raise ValueError("receipt exceeds 2 MB")
        r = json.loads(data)
        validate(r)
        if args.expect_run is not None:
            if not RUN_ID.fullmatch(args.expect_run):
                raise ValueError("invalid expected run ID")
            if args.expect_run != r["run"]:
                raise ValueError(f"receipt belongs to {r['run']!r}, not expected run {args.expect_run!r}")
        if args.action == "status":
            if args.max_age is not None and args.max_age <= 0:
                raise ValueError("--max-age must be positive")
            now = utc_time(args.as_of) if args.as_of else datetime.now(timezone.utc)
            summary = {k: r[k] for k in ("run", "state", "recorded_at", "note")}
            summary.update({"artifact_count": len(r["artifacts"]), "verified": False})
            summary.update(observation(r, now, args.max_age))
            print(json.dumps(summary))
            return 0
        root = args.root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("root must be a directory")
        for row in r["artifacts"]:
            if fingerprint(root, row["path"]) != row:
                raise ValueError(f"artifact differs: {row['path']!r}")
        print(f"Verified {len(r['artifacts'])} artifact(s).")
        return 0
    except (OSError, ValueError) as e:
        print(f"run-receipt: {e}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
