"""`flex new entity <Name>`: scaffold model, repository, service, route and test."""
from __future__ import annotations

import argparse
import keyword
import re
import sys
from importlib import resources
from pathlib import Path
from string import Template

_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")

# template name -> output path (relative to --out)
_FILES = {
    "model": "models/{snake}.py",
    "repository": "repositories/{snake}_repository.py",
    "service": "services/{snake}_service.py",
    "route": "api/routes/{plural}.py",
    "test": "tests/test_{snake}.py",
}


def _snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def _plural(snake: str) -> str:
    if re.search(r"(s|x|z|ch|sh)$", snake):
        return snake + "es"
    if re.search(r"[^aeiou]y$", snake):
        return snake[:-1] + "ies"
    return snake + "s"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="flex")
    sub = p.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new").add_subparsers(dest="kind", required=True)
    ent = new.add_parser("entity", help="scaffold a CRUD entity")
    ent.add_argument("name")
    ent.add_argument("--out", default=".", help="project root (default: cwd)")
    args = p.parse_args(argv)

    # `Base` would shadow the imported declarative base inside the generated model.
    if not _NAME.fullmatch(args.name) or keyword.iskeyword(args.name) or args.name == "Base":
        print(f"invalid name {args.name!r}: use CamelCase, e.g. Invoice", file=sys.stderr)
        return 2
    snake = _snake(args.name)
    plural = _plural(snake)
    out = Path(args.out)
    # Generated imports are rooted at --out; prefix these if your code lives in a package.
    values = {"name": args.name, "snake": snake, "plural": plural, "models_pkg": "models",
              "repositories_pkg": "repositories", "services_pkg": "services"}
    targets = {key: out / rel.format(snake=snake, plural=plural) for key, rel in _FILES.items()}
    clash = [str(t) for t in targets.values() if t.exists()]
    if clash:
        print("refusing to overwrite: " + ", ".join(clash), file=sys.stderr)
        return 1
    tdir = resources.files("flexkit.cli") / "templates"
    # Render everything first so a template error never leaves a half-written scaffold.
    rendered = {key: Template(tdir.joinpath(f"{key}.py.tmpl").read_text(encoding="utf-8")).substitute(values)
                for key in targets}
    for key, target in targets.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered[key], encoding="utf-8")
        print(f"created {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
