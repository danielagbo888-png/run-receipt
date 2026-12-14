# Run Receipt

When a long job stops, “Done” is not the same as “the files made it to the next machine.” Run Receipt records a worker's stated status, then lets the next person check the actual files, without installing an SDK or turning over a provider credential.

Requires Python 3.11+ and a filesystem supporting same-directory hard links. No third-party dependencies and no network calls. From this directory:

```sh
mkdir -p demo-results
printf 'solver exited 0\n' > demo-results/result.txt
python3 run_receipt.py record --root demo-results --out demo-001.json \
  --run demo-001 --state done --note "Synthetic example" result.txt
python3 run_receipt.py status demo-001.json
python3 run_receipt.py verify demo-001.json --root demo-results
```

Carry the JSON file and declared artifacts to the receiver, preserving relative paths. Re-run verify there with the new root. A missing, changed, or linked file fails with a nonzero exit. Existing receipts aren't overwritten; choose a fresh filename for each checkpoint. Copy the receipt privately if it contains project paths or notes. An empty receipt verifies zero files, not a successful run.

The status is a **claim by the writer**. A hash proves only byte agreement with a trusted receipt, not who produced it, whether the result is scientifically correct, or whether the run is actively executing. This isn't a signing tool, a watcher, or a scheduler. Work from directories you trust and only hash files once the writer has finished writing them; the CLI is not a security sandbox for adversarial or concurrently replaced files.

## Local checks

```sh
python3 -B -m unittest discover -s tests -v
bash examples/smoke.sh
```

Development status: early preview. The full test suite runs on Linux. A [synthetic Linux-to-macOS handoff](https://github.com/danielagbo888-png/run-receipt/actions/runs/49266392168) verified an intact file and rejected both edited bytes and a receipt for the wrong attempt. This checks handoff behavior in CI, not every platform or an agent integration. Code is released under the [MIT License](LICENSE).

## Status freshness

`status RECEIPT --max-age 900` labels a nonterminal claim as recent or stale.
Use a threshold appropriate to the reporting interval. Stale is not failed,
recent is not alive, and terminal is a reported outcome, not verification.
The output retains the original state and reports live status as unknown.
A future-dated report is called out separately. This does not prompt, restart,
or supervise an agent. Optional `--as-of YYYY-MM-DDTHH:MM:SSZ` supports replay.

## Retry handoffs

Use a distinct run ID for each attempt, such as `demo-001-a2` for the
replacement job. Pass the expected ID from your job launcher to both readers:

```sh
python3 run_receipt.py status latest.json --expect-run demo-001-a2
python3 run_receipt.py verify latest.json --root results --expect-run demo-001-a2
```

A late receipt from the original job may have valid hashes but cannot stand in
for the replacement. This checks an ID you supply; it does not guess which
attempt is current or authenticate a receipt from an untrusted source.
