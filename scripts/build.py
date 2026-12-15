#!/usr/bin/env python3
"""Validate the source snapshot and assemble the static GitHub Pages site."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from shutil import copy2, copytree
import subprocess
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


def read_feature_config(source: Path) -> dict:
    path = source / "data" / "features.json"
    if not path.is_file():
        return {}
    config = read_json(path)
    if not isinstance(config, dict):
        raise MatrixError("feature config must be a JSON object")
    for name, enabled in config.items():
        if not isinstance(name, str) or type(enabled) is not bool:
            raise MatrixError("feature config values must be booleans")
    return config


def apply_feature_config(staged: Path, features: dict) -> None:
    index = staged / "index.html"
    html = index.read_text(encoding="utf-8")
    mappings = {
        "eksCompatibilityExplorer": "eksCompatibilityExplorer",
        "awsVersionAudit": "awsVersionAudit",
        "sloCalculator": "sloCalculator",
        "kubectlToolkit": "kubectlToolkit",
        "timezoneConverter": "timezoneConverter",
        "eksUpgradeGuidance": "eksUpgradeGuidance",
    }
    for feature in mappings:
        if not features.get(feature, True):
            html = re.sub(
                rf"<!-- feature:{feature}:start -->.*?"
                rf"<!-- feature:{feature}:end -->",
                "",
                html,
                flags=re.DOTALL,
            )
    index.write_text(html, encoding="utf-8")

    sitemap = staged / "sitemap.xml"
    sitemap_text = sitemap.read_text(encoding="utf-8")
    route_mappings = {
        "eksCompatibilityExplorer": "/explorer/",
        "awsVersionAudit": "/tools/aws-audit/",
        "sloCalculator": "/tools/slo/",
        "kubectlToolkit": "/tools/kubectl/",
        "timezoneConverter": "/tools/timezone/",
        "eksUpgradeGuidance": "/tools/upgrade/",
    }
    for feature, route in route_mappings.items():
        if not features.get(feature, True):
            escaped = re.escape(route)
            sitemap_text = re.sub(
                rf"\s*<url><loc>https://venkube\.com{escaped}</loc></url>",
                "",
                sitemap_text,
            )
    sitemap.write_text(sitemap_text, encoding="utf-8")


def build(source: Path, output: Path, *, now: datetime | None = None) -> None:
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
    required_tools = (
        tools / "kubectl",
        tools / "timezone",
        tools / "slo",
    )
    features = read_feature_config(source)
    if features.get("eksCompatibilityExplorer", True):
        required_tools = (explorer,) + required_tools
    for tool in required_tools:
        if tool.is_symlink() or not tool.is_dir():
            raise MatrixError(f"missing tool source directory: {tool}")
    for filename in ROOT_ASSETS:
        _require_asset(source / filename)
    if features.get("eksCompatibilityExplorer", True):
        for filename in EXPLORER_ASSETS:
            _require_asset(explorer / filename)
    utility_dirs = sorted(path for path in tools.iterdir()
                          if path != explorer and path.is_dir() and not path.name.startswith("."))
    for tool in utility_dirs:
        if tool.is_symlink():
            raise MatrixError(f"tool source directory cannot be a symbolic link: {tool}")
        _require_asset(tool / "index.html")
    directory_features = {
        "aws-audit": "awsVersionAudit",
        "upgrade": "eksUpgradeGuidance",
        "kubectl": "kubectlToolkit",
        "timezone": "timezoneConverter",
        "slo": "sloCalculator",
    }
    utility_dirs = [
        tool for tool in utility_dirs
        if features.get(directory_features.get(tool.name, ""), True)
    ]
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".venkube-build-", dir=output.parent) as staging:
        staged = Path(staging) / "site"
        previous = Path(staging) / "previous"
        staged.mkdir()
        for filename in ROOT_ASSETS:
            copy2(source / filename, staged / filename)
        copytree(source / "contact", staged / "contact", ignore=_ignore_nonpublic)
        if features.get("eksCompatibilityExplorer", True):
            copytree(explorer, staged / "explorer", ignore=_ignore_nonpublic)
        for tool in utility_dirs:
            copytree(tool, staged / "tools" / tool.name, ignore=_ignore_nonpublic)
        apply_feature_config(staged, features)
        build_time = now or datetime.now(timezone.utc)
        if build_time.utcoffset() is None:
            raise MatrixError("build time must include a timezone")
        built_at = build_time.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        snapshot_data = None
        if features.get("eksCompatibilityExplorer", True):
            snapshot = staged / "explorer" / "matrix.json"
            snapshot_data = read_json(snapshot)
            validate_snapshot(snapshot_data)
            snapshot_data["builtAt"] = built_at
            snapshot.write_text(
                json.dumps(snapshot_data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8",
            )
            copy2(snapshot, staged / "matrix.json")
        if features.get("eksUpgradeGuidance", True):
            upgrade_snapshot = staged / "tools" / "upgrade" / "upgrade.json"
            if upgrade_snapshot.is_file():
                upgrade_data = read_json(upgrade_snapshot)
                upgrade_data["builtAt"] = built_at
                upgrade_snapshot.write_text(
                    json.dumps(upgrade_data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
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
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="refresh public snapshots before assembling the deployment",
    )
    args = parser.parse_args()
    try:
        if args.refresh:
            features = read_feature_config(ROOT)
            if features.get("eksCompatibilityExplorer", True):
                if __package__:
                    from .generate_matrix import refresh
                else:
                    from generate_matrix import refresh
                try:
                    refresh(ROOT / "data", ROOT / SNAPSHOT_PATH)
                except (OSError, ValueError, RuntimeError) as error:
                    print(f"Snapshot refresh failed; keeping the last valid snapshot: {error}", file=sys.stderr)

            upgrade_generator = ROOT / "scripts" / "generate_upgrade_snapshot.py"
            if features.get("eksUpgradeGuidance", True):
                upgrade = subprocess.run(
                    [sys.executable, str(upgrade_generator)],
                    cwd=str(ROOT),
                    check=False,
                )
                if upgrade.returncode != 0:
                    print(
                        "Upgrade snapshot refresh failed; keeping the last valid upgrade snapshot.",
                        file=sys.stderr,
                    )
        build(args.source, args.output)
    except (MatrixError, OSError) as error:
        print(f"Site build failed: {error}", file=sys.stderr)
        return 1
    print(f"Built static site in {args.output}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
