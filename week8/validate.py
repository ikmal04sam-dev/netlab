#!/usr/bin/env python3
"""Check an intent file against wic2005-intent.yang, with yanglint, before anything touches the network.

    python3 validate.py intent.yaml                     # exit 0 if valid, 1 if not
    python3 validate.py intent.yaml --emit-json x.json  # also write the JSON that was checked

The RULES live in your YANG module, not here. This script only translates intent.yaml into the
JSON encoding of your model (RFC 7951) and asks yanglint. Keep it that way: a rule checked in
Python instead of YANG doesn't count.

Run this in the yanglab container with PyYAML and yanglint installed.
"""
import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

import yaml

HERE = pathlib.Path(__file__).resolve().parent
MODULE = HERE / "wic2005-intent.yang"


def to_json(intent):
    """intent.yaml's structure -> RFC 7951 JSON for your module.

    Copy the values across as they are, even wrong ones: a VLAN 4095 in the YAML must reach
    yanglint as 4095, so that your model is what rejects it.
    """
    acl_entries = intent.get("acl", [])
    if isinstance(acl_entries, list):
        acl_entries = [acl_entry_to_json(item) for item in acl_entries]

    return {
        "wic2005-intent:vlans": {
            "vlan": intent.get("vlans", []),
        },
        "wic2005-intent:acl": {
            "entry": acl_entries,
        },
    }


def acl_entry_to_json(item):
    if not isinstance(item, dict):
        return item
    entry = item.copy()
    for field in ("src", "dst"):
        if field in entry:
            entry.setdefault(f"{field}-prefix", entry.pop(field))
    return entry


def validate(path, emit=None):
    """(ok, message). Writes the JSON to `emit` first, valid or not, when asked to."""
    try:
        intent = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, yaml.YAMLError) as e:
        return False, f"can't read {path}: {e}"
    if not isinstance(intent, dict):
        return False, f"{path} isn't a YAML mapping"
    try:
        data = json.dumps(to_json(intent), indent=2, allow_nan=False)
    except (TypeError, ValueError) as e:
        return False, f"can't encode {path} as JSON: {e}"
    if emit:
        pathlib.Path(emit).write_text(data + "\n", encoding="utf-8")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(data)
    try:
        p = subprocess.run(["yanglint", "-t", "config", str(MODULE), f.name], capture_output=True, text=True)
    except OSError as e:
        return False, f"can't run yanglint: {e}"
    finally:
        pathlib.Path(f.name).unlink()
    lines = [line for line in (p.stdout + p.stderr).splitlines() if not line.startswith("YANGLINT[E]")]
    return p.returncode == 0, "\n".join(lines).strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("intent")
    ap.add_argument("--emit-json", metavar="FILE")
    a = ap.parse_args()
    ok, msg = validate(a.intent, a.emit_json)
    if ok:
        print(f"VALID: {a.intent} matches {MODULE.name}")
        return 0
    print(f"INVALID: {a.intent}")
    print(msg)
    return 1


if __name__ == "__main__":
    sys.exit(main())
