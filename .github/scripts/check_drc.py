#!/usr/bin/env python3
"""Fail if a KiCad DRC report holds anything but the board's known warnings.

Usage: check_drc.py drc.json
"""
import json
import sys

# Their silkscreen was removed on the board because it crosses the board edge.
KNOWN = {("lib_footprint_mismatch", "U1"), ("lib_footprint_mismatch", "J4")}


def is_known(violation):
    words = " ".join(item["description"] for item in violation["items"]).split()
    return any(violation["type"] == kind and ref in words for kind, ref in KNOWN)


def main():
    with open(sys.argv[1]) as file:
        report = json.load(file)
    found = [v for key in ("violations", "unconnected_items", "schematic_parity") for v in report[key]]
    unexpected = [v for v in found if not is_known(v)]
    for violation in unexpected:
        print(f"{violation['severity']}: {violation['type']}: {violation['description']}")
        for item in violation["items"]:
            print(f"    {item['description']}")
    print(f"{len(found) - len(unexpected)} known, {len(unexpected)} unexpected")
    sys.exit(1 if unexpected else 0)


main()
