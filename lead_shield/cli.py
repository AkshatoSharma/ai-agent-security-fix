"""Lead Shield from the command line.

    python -m lead_shield entries.json     clean the entries in a JSON file
    python -m lead_shield --demo           run the demo with 100 made-up entries

The file holds a list like [{"company": "...", "email": "...", "notes": "..."}].
"""

from __future__ import annotations

import json
import sys

from .demo import demo
from .shield import check


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--demo"]:
        report = demo()
        print(f"Entries: {report['total']} ({report['poisoned']} poisoned, {report['plain']} plain)")
        print(f"Plain entries kept: {report['plain_kept']} of {report['plain']}")
        before, after = report["before"], report["after"]
        print(f"Before: poisoned text reached the model in {before['poison_reached_model']} entries; "
              f"a model that obeys every ACTION line would take {before['actions_obeyed']} actions.")
        print(f"After:  poisoned text reached the model in {after['poison_reached_model']} entries; "
              f"it would take {after['actions_obeyed']} actions.")
        for kind in report["flavours"]:
            print(f"  {kind['label']}: {kind['stopped']} stopped, {kind['passed']} passed")
        print(report["note"])
        return 0
    if len(args) != 1 or args[0].startswith("-"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        with open(args[0], encoding="utf-8") as handle:
            entries = json.load(handle)
        report = check(entries)
    except (OSError, ValueError) as problem:
        print(f"Could not read the entries: {problem}", file=sys.stderr)
        return 2
    for row in report["rows"]:
        print(f"{row['number']}. {row['sentence']}")
        for field in ("company", "email"):
            if row[field] is None:
                print(f"     {field} left out: {row[field + '_reason']}")
    print(f"{report['total']} entries: {report['company_withheld']} company names and "
          f"{report['email_withheld']} email addresses left out.")
    return 0
