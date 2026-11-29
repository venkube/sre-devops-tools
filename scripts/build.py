#!/usr/bin/env python3
"""Validate the source snapshot and assemble the static GitHub Pages site."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from shutil import copy2, copytree
import sys
from tempfile import TemporaryDirectory

if __package__:
    from .generate_matrix import MatrixError, ROOT, SNAPSHOT_PATH, read_json, validate_snapshot
else:
    from generate_matrix import MatrixError, ROOT, SNAPSHOT_PATH, read_json, validate_snapshot


ROOT_ASSETS = (
    "index.html", "landing.css", "landing.js", "product.css", "theme.js", "_headers",
    "robots.txt", "sitemap.xml", "404.html",
)
EXPLORER_ASSETS = (
    "index.html", "styles.css", "app.js", "evidence.js", "markdown.js", "render.js", "matrix.json",
)
ASSET_SUFFIXES = {
    ".html", ".css", ".js", ".mjs", ".json", ".svg", ".ico", ".png", ".jpg", ".jpeg",
    ".webp", ".avif", ".gif", ".woff", ".woff2",
}


def _require_asset(path: Path) -> None:
    if path.is_symlink() or not path.is_file():
        raise MatrixError(f"missing required site asset: {path}")


def _ignore_nonpublic(directory: str, entries: list[str]) -> list[str]:
    parent = Path(directory)
    ignored = []
    for entry in entries:
        path = parent / entry
        if (entry.startswith(".") or entry in {"__pycache__", "node_modules"} or path.is_symlink()
                or (not path.is_dir() and (not path.is_file() or path.suffix.lower() not in ASSET_SUFFIXES))):
            ignored.append(entry)
    return ignored


def build(source: Path, output: Path) -> None:
    source = Path(source).resolve()
    output = Path(output)
    if output.is_symlink():
        raise MatrixError(f"build output cannot be a symbolic link: {output}")
    output = output.resolve()
    tools = source / "tools"
    if output == source or output in source.parents or output == tools or tools in output.parents:
        raise MatrixError("the source and output directories must be separate")
    if output.exists() and not output.is_dir():
        raise MatrixError(f"build output must be a directory: {output}")
    if (source in output.parents and output.exists() and any(output.iterdir())
            and not (output / ".nojekyll").is_file()):
        raise MatrixError(f"build output must be empty or a previous site build: {output}")
    if tools.is_symlink() or not tools.is_dir():
        raise MatrixError(f"missing tool source directory: {tools}")
    explorer = (source / SNAPSHOT_PATH).parent
    for tool in (explorer, tools / "kubectl", tools / "timezone", tools / "slo"):
        if tool.is_symlink() or not tool.is_dir():
            raise MatrixError(f"missing tool source directory: {tool}")
    for filename in ROOT_ASSETS:
        _require_asset(source / filename)
    for filename in EXPLORER_ASSETS:
        _require_asset(explorer / filename)
    utility_dirs = sorted(path for path in tools.iterdir()
                          if path != explorer and path.is_dir() and not path.name.startswith("."))
    for tool in utility_dirs:
        if tool.is_symlink():
            raise MatrixError(f"tool source directory cannot be a symbolic link: {tool}")
        _require_asset(tool / "index.html")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".venkube-build-", dir=output.parent) as staging:
        staged = Path(staging) / "site"
        previous = Path(staging) / "previous"
        staged.mkdir()
        for filename in ROOT_ASSETS:
            copy2(source / filename, staged / filename)
        copytree(source / "contact", staged / "contact", ignore=_ignore_nonpublic)
        copytree(explorer, staged / "explorer", ignore=_ignore_nonpublic)
        for tool in utility_dirs:
            copytree(tool, staged / "tools" / tool.name, ignore=_ignore_nonpublic)
        snapshot = staged / "explorer" / "matrix.json"
        validate_snapshot(read_json(snapshot))
        copy2(snapshot, staged / "matrix.json")
        (staged / ".nojekyll").touch()
        if output.exists():
            os.replace(output, previous)
        try:
            os.replace(staged, output)
        except OSError:
            if previous.exists():
                os.replace(previous, output)
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT, help="project source directory")
    parser.add_argument("--output", type=Path, default=ROOT / "public", help="assembled site directory")
    args = parser.parse_args()
    try:
        build(args.source, args.output)
    except (MatrixError, OSError) as error:
        print(f"Site build failed: {error}", file=sys.stderr)
        return 1
    print(f"Built static site in {args.output}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
