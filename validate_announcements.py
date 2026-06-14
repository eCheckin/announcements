#!/usr/bin/env python3
"""
Validate echeckin announcement feed files before committing them.

Layout: {env}/{year}.json at the repo root (prod/2026.json, dev/2026.json, ...).
Public URL: https://echeckin.github.io/announcements/{env}/{year}.json

Two silent footguns this guards against:

  1. Unknown / misspelled keys are IGNORED by the client. Write "dismissable"
     instead of "dismissible" and the app just uses the default — no error,
     wrong behavior. This script rejects unknown keys.

  2. A single bad value (wrong type, bad date) can make a WHOLE file fail to
     decode -> the app shows NO announcements at all. This catches those before
     they ship.

Usage
-----
    python3 validate_announcements.py             # walk the current dir
    python3 validate_announcements.py prod dev    # specific folders
    python3 validate_announcements.py prod/2026.json

Exit code 0 = all good (warnings allowed). Exit code 1 = at least one error.

If the `jsonschema` package is installed it is used for full schema validation;
otherwise a built-in structural checker runs (no dependency). Semantic checks
(dates, id uniqueness, force-update sanity, ...) always run.
"""

import json
import os
import re
import sys
from datetime import datetime

SCHEMA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "announcements.schema.json")

# --- field spec for the built-in checker (mirrors announcements.schema.json) ---
TYPES = {"maintenance", "info", "news", "update"}
SEVERITIES = {"high", "normal"}
PLATFORMS = {"ios", "android", "web"}
DATE_FIELDS = ("start", "end", "publishedAt")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$")
LANG_RE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2,4})?$")

ANN_KEYS = {
    "id": str, "type": str, "severity": str, "title": str, "body": str,
    "start": str, "end": str, "publishedAt": str, "dismissible": bool,
    "platforms": list, "action": dict, "match": dict, "localized": dict,
}
ANN_REQUIRED = ("id", "type", "title", "body")
ACTION_KEYS = {"label": str, "url": str}
MATCH_KEYS = {"versions": list, "minVersion": str, "maxVersion": str}
LOCALIZED_KEYS = {"title": str, "body": str, "actionLabel": str, "actionUrl": str}


class Report:
    def __init__(self, path):
        self.path = path
        self.errors = []
        self.warnings = []

    def err(self, where, msg):
        self.errors.append(f"{where}: {msg}")

    def warn(self, where, msg):
        self.warnings.append(f"{where}: {msg}")

    def ok(self):
        return not self.errors


def parse_iso(value):
    """Return a datetime if value is strict ISO-8601 (no fractional secs), else None."""
    if not isinstance(value, str) or not ISO_RE.match(value):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Built-in structural validation (used when jsonschema is unavailable)
# ---------------------------------------------------------------------------
def check_known_keys(obj, allowed, where, rep):
    for key in obj:
        if key not in allowed:
            rep.err(where, f"unknown key '{key}' (typo? not in schema)")


def check_type(value, expected, where, field, rep):
    # bool is a subclass of int — guard against bool sneaking into non-bool
    if expected is bool and not isinstance(value, bool):
        rep.err(where, f"'{field}' must be a boolean")
        return False
    if expected is not bool and isinstance(value, bool):
        rep.err(where, f"'{field}' must be {expected.__name__}, got boolean")
        return False
    if not isinstance(value, expected):
        rep.err(where, f"'{field}' must be {expected.__name__}")
        return False
    return True


def structural_check(feed, rep):
    if not isinstance(feed, dict):
        rep.err("feed", "top level must be an object")
        return
    check_known_keys(feed, {"schema", "announcements"}, "feed", rep)
    if "schema" in feed and feed["schema"] != 1:
        rep.warn("feed", f"schema is {feed['schema']!r}, expected 1")
    anns = feed.get("announcements")
    if not isinstance(anns, list):
        rep.err("feed", "'announcements' is required and must be an array")
        return
    for i, a in enumerate(anns):
        where = f"announcements[{i}]"
        if not isinstance(a, dict):
            rep.err(where, "must be an object")
            continue
        check_known_keys(a, ANN_KEYS, where, rep)
        for field in ANN_REQUIRED:
            if field not in a:
                rep.err(where, f"missing required '{field}'")
        for field, value in a.items():
            if field in ANN_KEYS:
                check_type(value, ANN_KEYS[field], where, field, rep)
        # enums
        if isinstance(a.get("type"), str) and a["type"] not in TYPES:
            rep.err(where, f"type '{a['type']}' not in {sorted(TYPES)}")
        if isinstance(a.get("severity"), str) and a["severity"] not in SEVERITIES:
            rep.err(where, f"severity '{a['severity']}' not in {sorted(SEVERITIES)}")
        if isinstance(a.get("platforms"), list):
            for p in a["platforms"]:
                if p not in PLATFORMS:
                    rep.err(where, f"platform '{p}' not in {sorted(PLATFORMS)}")
        # nested
        if isinstance(a.get("action"), dict):
            check_known_keys(a["action"], ACTION_KEYS, f"{where}.action", rep)
            for f in ("label", "url"):
                if f not in a["action"]:
                    rep.err(f"{where}.action", f"missing required '{f}'")
        if isinstance(a.get("match"), dict):
            check_known_keys(a["match"], MATCH_KEYS, f"{where}.match", rep)
        if isinstance(a.get("localized"), dict):
            for lang, lc in a["localized"].items():
                lwhere = f"{where}.localized.{lang}"
                if not LANG_RE.match(lang):
                    rep.warn(lwhere, f"'{lang}' doesn't look like a language code")
                if isinstance(lc, dict):
                    check_known_keys(lc, LOCALIZED_KEYS, lwhere, rep)
                else:
                    rep.err(lwhere, "must be an object")


# ---------------------------------------------------------------------------
# Semantic checks (always run, on top of schema/structural validation)
# ---------------------------------------------------------------------------
def semantic_check(feed, rep):
    anns = feed.get("announcements")
    if not isinstance(anns, list):
        return
    seen_ids = {}
    for i, a in enumerate(anns):
        if not isinstance(a, dict):
            continue
        where = f"announcements[{i}]" + (f" (id={a.get('id')})" if a.get("id") else "")

        # unique id
        aid = a.get("id")
        if isinstance(aid, str):
            if aid in seen_ids:
                rep.err(where, f"duplicate id '{aid}' (also at index {seen_ids[aid]})")
            else:
                seen_ids[aid] = i

        # dates: strict ISO + ordering
        parsed = {}
        for f in DATE_FIELDS:
            if f in a:
                dt = parse_iso(a[f])
                if dt is None:
                    rep.err(where, f"'{f}'={a[f]!r} is not strict ISO-8601 "
                                   f"(need e.g. 2026-06-14T02:00:00Z, no milliseconds) "
                                   f"— this can make the WHOLE file fail to decode")
                else:
                    parsed[f] = dt
        if "start" in parsed and "end" in parsed and parsed["end"] < parsed["start"]:
            rep.err(where, "'end' is before 'start'")

        atype = a.get("type")
        dismissible = a.get("dismissible", True)

        # match only meaningful on update
        if "match" in a and atype != "update":
            rep.warn(where, "'match' is ignored for non-update types")

        # force-update sanity
        is_force = atype == "update" and dismissible is False
        if is_force and not a.get("action"):
            rep.warn(where, "force-update (dismissible:false) has no 'action' — "
                            "users get a non-dismissible pop-up with no store link")
        if dismissible is False and atype != "update":
            rep.warn(where, "dismissible:false has no effect on non-update types "
                            "(only type:update can hard-gate)")

        # high severity reminder needs a start (n/a for force-update, which shows anyway)
        if a.get("severity") == "high" and "start" not in a and atype != "update":
            rep.warn(where, "severity:high without 'start' — the 24h reminder can't fire")

        # localized entries shouldn't be empty
        if isinstance(a.get("localized"), dict):
            for lang, lc in a["localized"].items():
                if isinstance(lc, dict) and not any(k in lc for k in ("title", "body")):
                    rep.warn(f"{where}.localized.{lang}", "no title/body — falls back to default")


# ---------------------------------------------------------------------------
def validate_file(path):
    rep = Report(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            feed = json.load(f)
    except json.JSONDecodeError as e:
        rep.err("json", f"invalid JSON: {e}")
        return rep
    except OSError as e:
        rep.err("file", str(e))
        return rep

    # Schema validation: prefer jsonschema, else built-in structural checker.
    try:
        import jsonschema  # type: ignore
        with open(SCHEMA_FILE, "r", encoding="utf-8") as sf:
            schema = json.load(sf)
        validator = jsonschema.Draft202012Validator(schema)
        for e in sorted(validator.iter_errors(feed), key=lambda e: list(e.path)):
            loc = "feed" + "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in e.path)
            rep.err(loc, e.message)
    except ImportError:
        structural_check(feed, rep)

    semantic_check(feed, rep)
    return rep


def gather_paths(args):
    paths = []
    for arg in args:
        if os.path.isdir(arg):
            for root, dirs, files in os.walk(arg):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for fn in sorted(files):
                    if fn.endswith(".json"):
                        paths.append(os.path.join(root, fn))
        else:
            paths.append(arg)
    return paths


def main():
    args = sys.argv[1:] or ["."]
    paths = gather_paths(args)
    # don't validate the schema file itself
    paths = [p for p in paths if os.path.basename(p) != os.path.basename(SCHEMA_FILE)]
    if not paths:
        print("No .json feed files found.")
        return 1

    any_error = False
    for path in paths:
        rep = validate_file(path)
        status = "OK" if rep.ok() else "FAIL"
        print(f"\n=== {path} : {status} ===")
        for e in rep.errors:
            print(f"  ERROR   {e}")
        for w in rep.warnings:
            print(f"  warning {w}")
        if rep.ok() and not rep.warnings:
            print("  (no issues)")
        any_error = any_error or not rep.ok()

    print()
    return 1 if any_error else 0


if __name__ == "__main__":
    sys.exit(main())
