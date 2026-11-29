#!/usr/bin/env python3
"""Generate a validated EKS compatibility snapshot from public sources."""

from __future__ import annotations

import argparse
from datetime import date, datetime
from functools import partial
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from . import matrix_model as model
else:
    import matrix_model as model


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_PATH = Path("tools/explorer/matrix.json")
DEFAULT_TIMEOUT = 12.0
MatrixError = model.MatrixError
parse_range = model.parse_range
range_matches = model.range_matches
version_key = model.version_key
RELEASE_FIELDS = (
    "latest", "releaseDate", "eolDate", "kubernetesRange", "testedKubernetesRange", "statedKubernetesRange",
    "evidenceUrl", "sourceCommit", "reviewDate", "caveat",
)
EVIDENCE_FIELDS = ("latest", "kubernetesRange", "testedKubernetesRange", "statedKubernetesRange", "claim")
OVERRIDE_FIELDS = ("claim", "rationale", "evidenceUrl", "reviewDate", "caveat")
EKS_FIELDS = ("version", "platformVersion", "releaseDate", "standardSupportEnd", "extendedSupportEnd")


class FetchError(RuntimeError):
    """A public source could not be downloaded."""


class PublicRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        model.require_url(new_url, "source redirect URL")
        return super().redirect_request(request, file, code, message, headers, new_url)


def _unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise MatrixError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise MatrixError(f"non-JSON numeric constant {value!r}")


def read_json(path: Path):
    try:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except (OSError, UnicodeError, ValueError) as error:
        raise MatrixError(f"could not read {path}: {error}") from error


def load_config(data_dir: Path) -> dict:
    data_dir = Path(data_dir)
    config = {name: read_json(data_dir / f"{name}.json") for name in ("settings", "components", "overrides")}
    validate_config(config)
    return config


def validate_config(config: dict) -> None:
    config = model.require_object(config, "configuration")
    settings = model.require_object(config.get("settings"), "settings")
    size = settings.get("maxEksVersions")
    if type(size) is not int or size < 1:
        raise MatrixError("settings.maxEksVersions must be a positive integer")
    for key in ("eksLifecycleSource", "eksPlatformSource", "eksHistorySource"):
        if key in settings:
            model.validate_source(settings[key], f"settings.{key}")
    components = model.require_list(config.get("components"), "components")
    if not components:
        raise MatrixError("components must include at least one component")
    ids = set()
    for index, component in enumerate(components):
        label = f"components[{index}]"
        component = model.require_object(component, label)
        component_id = model.require_text(component.get("id"), f"{label}.id")
        if not model.IDENTIFIER.fullmatch(component_id):
            raise MatrixError(f"{label}.id must be a lowercase, hyphen-separated identifier")
        if component_id in ids:
            raise MatrixError(f"duplicate component ID {component_id!r}")
        ids.add(component_id)
        model.require_text(component.get("name"), f"{label}.name")
        model.require_text(component.get("category"), f"{label}.category")
        model.validate_source(component.get("source"), f"{label}.source")
    override_keys = set()
    for index, override in enumerate(model.require_list(config.get("overrides"), "overrides")):
        label = f"overrides[{index}]"
        model.validate_override(override, label)
        component_id = model.require_text(override.get("componentId"), f"{label}.componentId")
        if component_id not in ids:
            raise MatrixError(f"{label}.componentId references an unknown component {component_id!r}")
        version = model.require_eks_version(override.get("eksVersion"), f"{label}.eksVersion")
        line = model.require_text(override.get("line"), f"{label}.line")
        version_key(line)
        key = component_id, version, line
        if key in override_keys:
            raise MatrixError(f"duplicate override for {component_id} / {version} / {line}")
        override_keys.add(key)


def fetch_public(url: str, *, timeout: float = DEFAULT_TIMEOUT) -> bytes:
    model.require_url(url, "source URL")
    request = Request(url, headers={"User-Agent": "EKS-Compatibility-Explorer/1.0 (public evidence snapshot)"})
    try:
        with build_opener(PublicRedirectHandler()).open(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as error:
        raise FetchError(f"could not fetch {url}: HTTP {error.code} {error.reason}") from error
    except (HTTPException, URLError, OSError, ValueError) as error:
        raise FetchError(f"could not fetch {url}: {error}") from error


def _validate_eks(record: dict, label: str, as_of: date) -> None:
    model.require_object(record, label)
    model.require_eks_version(record.get("version"), f"{label}.version")
    if record.get("platformVersion") is not None:
        model.require_text(record["platformVersion"], f"{label}.platformVersion")
    release = model.require_date(record.get("releaseDate"), f"{label}.releaseDate")
    standard = model.require_date(record.get("standardSupportEnd"), f"{label}.standardSupportEnd")
    extended = model.require_date(record.get("extendedSupportEnd"), f"{label}.extendedSupportEnd", optional=True)
    if release > as_of:
        raise MatrixError(f"{label}.releaseDate is after the snapshot date")
    if release > standard or (extended is not None and standard > extended):
        raise MatrixError(f"{label} has inconsistent lifecycle dates")
    if record.get("phase") != model.eks_phase(record, as_of):
        raise MatrixError(f"{label}.phase does not match its lifecycle dates")


def _release_ranges(record: dict, label: str) -> dict:
    ranges = {}
    fields = ("testedKubernetesRange", "statedKubernetesRange")
    if any(record.get(field) is not None for field in fields):
        model.require_text(record.get("kubernetesRange"), f"{label}.kubernetesRange")
    else:
        fields = ("kubernetesRange",)
    for field in fields:
        value = record.get(field)
        if value is None:
            continue
        try:
            ranges[field] = parse_range(value)
        except MatrixError as error:
            raise MatrixError(f"{label}.{field}: {error}") from error
    return ranges


def _validate_release(record: dict, label: str, as_of: date) -> dict:
    model.require_object(record, label)
    version_key(model.require_text(record.get("line"), f"{label}.line"))
    for field in ("latest", "caveat"):
        if record.get(field) is not None:
            model.require_text(record[field], f"{label}.{field}")
    release = model.require_date(record.get("releaseDate"), f"{label}.releaseDate", optional=True)
    end = model.require_date(record.get("eolDate"), f"{label}.eolDate", optional=True)
    reviewed = model.require_date(record.get("reviewDate"), f"{label}.reviewDate", optional=True)
    if release is not None and release > as_of:
        raise MatrixError(f"{label}.releaseDate is after the snapshot date")
    if release is not None and end is not None and end < release:
        raise MatrixError(f"{label}.eolDate precedes its release date")
    if reviewed is not None and reviewed > as_of:
        raise MatrixError(f"{label}.reviewDate is after the snapshot date")
    claim = model.require_enum(record.get("claim"), model.CLAIMS, f"{label}.claim")
    lifecycle = model.require_enum(record.get("lifecycle"), model.LIFECYCLES, f"{label}.lifecycle")
    if lifecycle != model.release_lifecycle(record.get("eolDate"), lifecycle, as_of):
        raise MatrixError(f"{label}.lifecycle does not match its end-of-life date")
    url = record.get("evidenceUrl")
    if url is not None:
        model.require_url(url, f"{label}.evidenceUrl")
    sha = record.get("sourceCommit")
    if sha is not None and (not isinstance(sha, str) or not model.COMMIT.fullmatch(sha)):
        raise MatrixError(f"{label}.sourceCommit must be a complete Git commit SHA")
    ranges = _release_ranges(record, label)
    if claim != "needs-review" and (url is None or not ranges):
        raise MatrixError(f"{label} requires a public evidence URL and Kubernetes range for a {claim} claim")
    strongest = {"testedKubernetesRange": "tested", "statedKubernetesRange": "stated"}
    for field, claim_type in strongest.items():
        if field in ranges:
            if claim != claim_type:
                raise MatrixError(f"{label}.claim must be {claim_type} for its published evidence")
            break
    return ranges


def _claim_for_version(record: dict, version: str, ranges: dict) -> str:
    if version in record["overrides"]:
        return record["overrides"][version]["claim"]
    if "testedKubernetesRange" in ranges or "statedKubernetesRange" in ranges:
        for field, claim in (("testedKubernetesRange", "tested"), ("statedKubernetesRange", "stated")):
            if field in ranges and ranges[field].matches(version):
                return claim
        return "needs-review"
    if "kubernetesRange" in ranges and ranges["kubernetesRange"].matches(version):
        return record["claim"]
    return "needs-review"


def _source_entry(source: dict) -> dict:
    return {"name": source["name"], "url": source["url"]}


def _sort_releases(records: list) -> list:
    return sorted(records, key=lambda record: (version_key(record["line"]), record["line"]), reverse=True)


def _retain_release_coverage(records, versions, limit):
    ordered = _sort_releases(records)
    retained = ordered[:limit]
    missing = set(versions)
    for record in retained:
        missing.difference_update(
            version for version, claim in record["compatibility"].items() if claim != "needs-review"
        )
    for record in ordered[limit:]:
        covered = {version for version in missing if record["compatibility"][version] != "needs-review"}
        if covered:
            retained.append(record)
            missing.difference_update(covered)
        if not missing:
            break
    return retained


def build_snapshot(config: dict, upstream: dict, previous: dict | None = None, *, now: datetime | None = None) -> dict:
    validate_config(config)
    if previous is not None:
        validate_snapshot(previous)
    upstream = model.require_object(upstream, "upstream data")
    generated_at = model.timestamp_at(now)
    as_of = model.require_timestamp(generated_at, "generatedAt").date()
    eks_records = []
    published_versions = set()
    for raw in model.require_list(upstream.get("eksVersions"), "upstream EKS versions"):
        raw = model.require_object(raw, "upstream EKS version")
        version = model.require_eks_version(raw.get("version"), "upstream EKS version")
        if version in published_versions:
            raise MatrixError(f"duplicate published EKS version {version!r}")
        published_versions.add(version)
        record = {key: raw.get(key) for key in EKS_FIELDS}
        record["phase"] = model.eks_phase(record, as_of)
        _validate_eks(record, f"EKS {version}", as_of)
        eks_records.append(record)
    if not eks_records:
        raise MatrixError("upstream EKS versions returned no published releases")
    eks_records.sort(key=lambda record: version_key(record["version"]), reverse=True)
    eks_records = eks_records[:config["settings"]["maxEksVersions"]]
    versions = [record["version"] for record in eks_records]

    source_list = model.require_list(upstream.get("sources"), "upstream sources").copy()
    source_list.extend(component["source"] for component in config["components"])
    source_list.extend({"name": "Public evidence override", "url": override["evidenceUrl"]} for override in config["overrides"])
    sources = {}
    for source in source_list:
        model.validate_source(source, "public source")
        sources.setdefault(source["url"], _source_entry(source))

    overrides = {}
    for override in config["overrides"]:
        version = override["eksVersion"]
        if version not in published_versions:
            raise MatrixError(f"override references unpublished EKS version {version!r}")
        if model.require_date(override["reviewDate"], "override reviewDate") > as_of:
            raise MatrixError(f"override reviewDate is after the snapshot date for {override['componentId']} / {version}")
        key = override["componentId"], override["line"]
        overrides.setdefault(key, {})[version] = {field: override[field] for field in OVERRIDE_FIELDS}

    raw_components = model.require_object(upstream.get("components"), "upstream component releases")
    if raw_components.keys() != {component["id"] for component in config["components"]}:
        raise MatrixError("upstream component releases must include each configured component ID exactly once")
    components = []
    for definition in config["components"]:
        component_id = definition["id"]
        raw_records = model.require_list(raw_components[component_id], f"{component_id} release records")
        release_records = []
        lines = set()
        for raw in raw_records:
            raw = model.require_object(raw, f"{component_id} release record")
            line = model.require_text(raw.get("line"), f"{component_id} release line")
            if line in lines:
                raise MatrixError(f"duplicate {component_id} release line {line!r}")
            lines.add(line)
            label = f"{component_id} release {line}"
            record = {key: raw.get(key) for key in RELEASE_FIELDS}
            record["line"] = line
            record["claim"] = raw.get("claim", "needs-review")
            record["lifecycle"] = model.release_lifecycle(record["eolDate"], raw.get("lifecycle", "unknown"), as_of)
            ranges = _validate_release(record, label, as_of)
            scoped = overrides.pop((component_id, line), {})
            record["overrides"] = {version: scoped[version] for version in versions if version in scoped}
            record["compatibility"] = {version: _claim_for_version(record, version, ranges) for version in versions}
            release_records.append(record)
        component = {key: definition[key] for key in ("id", "name", "category")}
        component["source"] = _source_entry(definition["source"])
        limit = model.MAX_RELEASE_LINES
        if definition.get("adapter") == "aws-add-on":
            limit = max(limit, len(versions))
        elif definition.get("adapter") == "karpenter":
            limit += model.MAX_KARPENTER_ARCHIVE_LINES
        component["releaseCycles"] = _retain_release_coverage(release_records, versions, limit)
        components.append(component)
    if overrides:
        component_id, line = next(iter(overrides))
        raise MatrixError(f"override references unknown {component_id} release line {line!r}")

    snapshot = {
        "schemaVersion": model.SCHEMA_VERSION,
        "generatedAt": generated_at,
        "sources": sorted(sources.values(), key=lambda entry: entry["url"]),
        "eksVersions": eks_records,
        "defaultEksVersion": versions[min(1, len(versions) - 1)],
        "components": components,
    }
    snapshot["changes"] = diff_snapshots(previous, snapshot)
    validate_snapshot(snapshot)
    return snapshot


def validate_snapshot(snapshot: dict) -> None:
    snapshot = model.require_object(snapshot, "snapshot")
    if type(snapshot.get("schemaVersion")) is not int or snapshot["schemaVersion"] != model.SCHEMA_VERSION:
        raise MatrixError(f"snapshot.schemaVersion must be {model.SCHEMA_VERSION}")
    as_of = model.require_timestamp(snapshot.get("generatedAt"), "snapshot.generatedAt").date()
    source_urls = set()
    for source in model.require_list(snapshot.get("sources"), "snapshot.sources"):
        model.validate_source(source, "snapshot source")
        if source["url"] in source_urls:
            raise MatrixError(f"duplicate snapshot source URL {source['url']!r}")
        source_urls.add(source["url"])
    if not source_urls:
        raise MatrixError("snapshot.sources must include public sources")

    versions = []
    for record in model.require_list(snapshot.get("eksVersions"), "snapshot.eksVersions"):
        _validate_eks(record, "snapshot EKS version", as_of)
        versions.append(record["version"])
    if not versions or len(set(versions)) != len(versions) or sorted(versions, key=version_key, reverse=True) != versions:
        raise MatrixError("snapshot.eksVersions must contain distinct published versions, newest first")
    if snapshot.get("defaultEksVersion") != versions[min(1, len(versions) - 1)]:
        raise MatrixError("snapshot.defaultEksVersion must be the second-newest published version when available")

    ids = set()
    for component in model.require_list(snapshot.get("components"), "snapshot.components"):
        component = model.require_object(component, "snapshot component")
        component_id = model.require_text(component.get("id"), "snapshot component ID")
        if not model.IDENTIFIER.fullmatch(component_id) or component_id in ids:
            raise MatrixError(f"invalid or duplicate snapshot component ID {component_id!r}")
        ids.add(component_id)
        model.require_text(component.get("name"), f"{component_id}.name")
        model.require_text(component.get("category"), f"{component_id}.category")
        model.validate_source(component.get("source"), f"{component_id}.source")
        if component["source"]["url"] not in source_urls:
            raise MatrixError(f"{component_id}.source must reference a snapshot source")
        records = model.require_list(component.get("releaseCycles"), f"{component_id}.releaseCycles")
        limit = max(model.MAX_RELEASE_LINES, len(versions))
        if component_id == "karpenter":
            limit = model.MAX_RELEASE_LINES + model.MAX_KARPENTER_ARCHIVE_LINES
        if len(records) > limit + len(versions):
            raise MatrixError(f"{component_id} retains too many release lines for the EKS window")
        lines = set()
        for record in records:
            label = f"{component_id} release"
            ranges = _validate_release(record, label, as_of)
            if record["line"] in lines:
                raise MatrixError(f"duplicate {label} line {record['line']!r}")
            lines.add(record["line"])
            overrides = model.require_object(record.get("overrides"), f"{label}.overrides")
            for version, override in overrides.items():
                if version not in versions:
                    raise MatrixError(f"{label}.overrides references unknown EKS version {version!r}")
                model.validate_override(override, f"{label} override")
                if model.require_date(override["reviewDate"], f"{label} override reviewDate") > as_of:
                    raise MatrixError(f"{label} override reviewDate is after the snapshot date")
            compatibility = model.require_object(record.get("compatibility"), f"{label}.compatibility")
            expected = {version: _claim_for_version(record, version, ranges) for version in versions}
            if compatibility != expected:
                raise MatrixError(f"{label}.compatibility does not match its published ranges and overrides")
        if _sort_releases(records) != records:
            raise MatrixError(f"{component_id} release lines must be newest first")
    if not ids:
        raise MatrixError("snapshot.components must include at least one component")
    _validate_changes(snapshot.get("changes"))


def _validate_changes(changes) -> None:
    changes = model.require_object(changes, "snapshot.changes")
    previous = changes.get("previousGeneratedAt")
    if previous is not None:
        model.require_timestamp(previous, "snapshot.changes.previousGeneratedAt")
    accepted = {
        "compatibility": {"mapping", "release-evidence", "override"},
        "sourceHashes": {"source-commit"},
        "metadata": {"sources", "eks-version", "component", "release", "release-metadata"},
    }
    for category, types in accepted.items():
        entries = model.require_list(changes.get(category), f"snapshot.changes.{category}")
        if previous is None and entries:
            raise MatrixError(f"snapshot.changes.{category} requires a previous snapshot timestamp")
        for entry in entries:
            entry = model.require_object(entry, f"snapshot.changes.{category} entry")
            model.require_enum(entry.get("type"), types, f"snapshot.changes.{category} entry type")
            if "before" not in entry or "after" not in entry or entry["before"] == entry["after"]:
                raise MatrixError(f"snapshot.changes.{category} entry must have distinct before and after values")


def _change(entries: list, kind: str, before, after, **identity) -> None:
    if before != after:
        entries.append({"type": kind, **identity, "before": before, "after": after})


def _indexed(records, field: str) -> dict:
    return {record[field]: record for record in records}


def _fields(record: dict, fields) -> dict:
    return {key: record.get(key) for key in fields}


def diff_snapshots(previous: dict | None, current: dict) -> dict:
    changes = {"previousGeneratedAt": None, "compatibility": [], "sourceHashes": [], "metadata": []}
    if previous is None:
        return changes
    changes["previousGeneratedAt"] = previous["generatedAt"]
    compatibility, source_hashes, metadata = (changes[key] for key in ("compatibility", "sourceHashes", "metadata"))
    _change(metadata, "sources", previous["sources"], current["sources"])
    old_eks = _indexed(previous["eksVersions"], "version")
    new_eks = _indexed(current["eksVersions"], "version")
    for version in sorted(old_eks.keys() | new_eks.keys(), key=version_key, reverse=True):
        _change(metadata, "eks-version", old_eks.get(version), new_eks.get(version), eksVersion=version)
    old_components = _indexed(previous["components"], "id")
    new_components = _indexed(current["components"], "id")
    for component_id in sorted(old_components.keys() | new_components.keys()):
        old = old_components.get(component_id, {})
        new = new_components.get(component_id, {})
        _change(metadata, "component", _fields(old, ("name", "category", "source")) if old else None,
                _fields(new, ("name", "category", "source")) if new else None, componentId=component_id)
        old_releases = _indexed(old.get("releaseCycles", []), "line")
        new_releases = _indexed(new.get("releaseCycles", []), "line")
        for line in sorted(old_releases.keys() | new_releases.keys(), key=lambda label: (version_key(label), label), reverse=True):
            before = old_releases.get(line, {})
            after = new_releases.get(line, {})
            identity = {"componentId": component_id, "line": line}
            if before and after:
                _change(compatibility, "release-evidence", _fields(before, EVIDENCE_FIELDS), _fields(after, EVIDENCE_FIELDS), **identity)
                old_commit, new_commit = before.get("sourceCommit"), after.get("sourceCommit")
                _change(source_hashes, "source-commit", old_commit, new_commit, **identity)
                fields = ("releaseDate", "eolDate", "lifecycle", "evidenceUrl", "reviewDate", "caveat")
                old_metadata, new_metadata = _fields(before, fields), _fields(after, fields)
                old_url = old_metadata["evidenceUrl"]
                pin_only = False
                if old_commit and new_commit and old_url and f"/{old_commit}/" in old_url:
                    pinned_url = old_url.replace(f"/{old_commit}/", f"/{new_commit}/", 1)
                    pin_only = {**old_metadata, "evidenceUrl": pinned_url} == new_metadata
                if not pin_only:
                    _change(metadata, "release-metadata", old_metadata, new_metadata, **identity)
            else:
                _change(metadata, "release", before or None, after or None, **identity)
            before_mapping, after_mapping = before.get("compatibility", {}), after.get("compatibility", {})
            before_overrides, after_overrides = before.get("overrides", {}), after.get("overrides", {})
            for version in sorted(before_mapping.keys() | after_mapping.keys(), key=version_key, reverse=True):
                _change(compatibility, "mapping", before_mapping.get(version, "needs-review"),
                        after_mapping.get(version, "needs-review"), eksVersion=version, **identity)
                _change(compatibility, "override", before_overrides.get(version), after_overrides.get(version), eksVersion=version, **identity)
    return changes


def write_snapshot(snapshot: dict, output: Path) -> None:
    validate_snapshot(snapshot)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=output.parent,
                                         prefix=f".{output.name}.", suffix=".tmp", delete=False) as stream:
            temporary_path = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        temporary_path.chmod(0o644)
        os.replace(temporary_path, output)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def refresh(data_dir: Path, output: Path, *, timeout: float = DEFAULT_TIMEOUT, collect=None,
            fetch=None, now: datetime | None = None) -> dict:
    if not math.isfinite(timeout) or timeout <= 0:
        raise MatrixError("timeout must be a positive number")
    config = load_config(data_dir)
    if collect is None:
        if __package__:
            from .extractors import collect
        else:
            from extractors import collect
    if fetch is None:
        fetch = partial(fetch_public, timeout=timeout)
    upstream = collect(config, fetch)
    output = Path(output)
    previous = read_json(output) if output.exists() else None
    snapshot = build_snapshot(config, upstream, previous, now=now)
    write_snapshot(snapshot, output)
    return snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data", help="configuration directory")
    parser.add_argument("--output", type=Path, default=ROOT / SNAPSHOT_PATH, help="snapshot output path")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="per-request timeout in seconds")
    args = parser.parse_args()
    try:
        snapshot = refresh(args.data_dir, args.output, timeout=args.timeout)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Snapshot refresh failed: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {args.output} with {len(snapshot['eksVersions'])} EKS versions and {len(snapshot['components'])} components.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
