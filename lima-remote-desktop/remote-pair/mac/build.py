#!/usr/bin/env python3
"""Build the two Mac clients and the separate Windows relay enrollment UI."""

import argparse
import configparser
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def profile(alias, entry):
    values = {
        "alias": (alias, "[a-z][a-z0-9-]{0,30}"),
        "login": (entry["user"], r"[A-Za-z0-9_.-]{1,64}"),
        "title": (entry["title"], r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,63}"),
        "domain": (entry.get("domain", ""), r"[A-Za-z0-9_.-]{0,64}"),
        "fingerprint": (entry["sha256"], "[A-Fa-f0-9]{64}"),
    }
    lines = []
    for name, (value, pattern) in values.items():
        if not re.fullmatch(pattern, value):
            raise ValueError(f"Invalid {name}")
        lines.append(f'let {name} = "{value}"')
    lines.append(r'let account = domain.isEmpty ? login : domain + "\\" + login')
    return "\n".join(lines) + "\n"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("targets", type=Path)
    cli.add_argument(
        "output", type=Path, help="New private directory outside this repository"
    )
    args = cli.parse_args()
    os.umask(0o077)
    for path in [args.targets, args.output]:
        if path.resolve().is_relative_to(HERE.parents[2]):
            cli.error(
                "Keep both private configuration and binaries outside the checkout"
            )
    config = configparser.ConfigParser(interpolation=None)
    with args.targets.open(encoding="utf-8") as src:
        config.read_file(src)
    if (
        len(config.sections()) != 2
        or sum(bool(config[h].get("domain")) for h in config.sections()) != 1
    ):
        cli.error("Expected one Windows section with a domain and one GNOME section")
    plan = []
    for alias in config.sections():
        settings = profile(alias, config[alias])
        if config[alias].get("domain"):
            plan.extend(
                [
                    ("windows", f"{alias}-rdp", settings),
                    ("enroll", f"{alias}-enroll-strix", settings),
                ]
            )
        else:
            plan.append(("gnome", f"{alias}-rdp", settings))
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=args.output) as tmp:
        constants = Path(tmp) / "Target.swift"
        for kind, name, settings in plan:
            constants.write_text(settings, encoding="utf-8")
            subprocess.run(
                [
                    "swiftc",
                    "-O",
                    HERE / "Credential.swift",
                    HERE / "Transport.swift",
                    constants,
                    HERE / kind / "main.swift",
                    "-o",
                    args.output / name,
                ],
                check=True,
            )
            print(f"Built {name}")


if __name__ == "__main__":
    main()
