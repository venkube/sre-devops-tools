"""Amazon EKS release calendar, platform build, and historical lifecycle readers."""

from datetime import datetime, timezone
import re

from .parsing import (
    MINOR, SourceError, html_document, parse_json, reported_date, require_table, table_rows,
    version_key,
)


CALENDAR_HEADER = (
    "Kubernetes version",
    "Upstream release",
    "Amazon EKS release",
    "End of standard support",
    "End of extended support",
)
PLATFORM_HEADER = (
    "Kubernetes version",
    "EKS platform version",
    "Release notes",
    "Release date",
)


def parse_lifecycle_api(content, product):
    body = parse_json(content)
    try:
        schema = body["schema_version"]
        result = body["result"]
        releases = result["releases"]
        name = result["name"]
    except (TypeError, KeyError) as error:
        raise SourceError("Expected an endoflife.date v1 product response") from error
    if (not isinstance(schema, str) or not schema.startswith("1.") or name != product
            or not isinstance(releases, list) or not releases):
        raise SourceError(f"Unexpected endoflife.date product or schema for {product}")
    if not all(isinstance(release, dict) and isinstance(release.get("name"), str) for release in releases):
        raise SourceError(f"Invalid endoflife.date releases for {product}")
    names = [release["name"] for release in releases]
    if len(names) != len(set(names)):
        raise SourceError(f"Duplicate endoflife.date releases for {product}")
    return {release["name"]: release for release in releases}


def parse_eks_calendar(content):
    rows = require_table(html_document(content), CALENDAR_HEADER)
    versions = {}
    for version, _, release, standard, extended in rows:
        if not re.fullmatch(MINOR, version) or version in versions:
            raise SourceError(f"Invalid or duplicate EKS calendar version: {version!r}")
        versions[version] = {
            "releaseDate": reported_date(release, optional=True),
            "standardSupportEnd": reported_date(standard, optional=True),
            "extendedSupportEnd": reported_date(extended, optional=True),
        }
    return versions


def parse_platform_versions(content):
    builds = {}
    for table in html_document(content).descendants("table"):
        rows = table_rows(table)
        if not rows or rows[0] != list(PLATFORM_HEADER):
            continue
        if len(rows) == 1:
            raise SourceError("Empty EKS platform build table")
        table_minor = None
        table_versions = []
        for row in rows[1:]:
            if len(row) != 4:
                raise SourceError("Unexpected EKS platform build row width")
            version, build, _, _ = row
            match = re.fullmatch(rf"({MINOR})(?:\.[0-9]+)?", version)
            build_match = re.fullmatch(r"eks\.([0-9]+)", build)
            if not match or not build_match:
                raise SourceError(f"Unexpected AWS platform version or build: {version!r}, {build!r}")
            if table_minor is None:
                table_minor = match[1]
            if table_minor != match[1]:
                raise SourceError("An EKS platform table combined different minor versions")
            table_versions.append((int(build_match[1]), build))
        if table_minor in builds:
            raise SourceError(f"Duplicate platform build tables for EKS {table_minor}")
        builds[table_minor] = max(table_versions)[1]
    if not builds:
        raise SourceError("Expected one or more EKS platform build tables")
    return builds


def parse_eks_versions(calendar, platform, history, *, as_of=None):
    """Prefer AWS's release/support calendar, using the v1 API for historical rows."""
    as_of = as_of or datetime.now(timezone.utc).date().isoformat()
    official = parse_eks_calendar(calendar)
    builds = parse_platform_versions(platform)
    archive = parse_lifecycle_api(history, "amazon-eks")
    published_labels = set(official) | set(archive)
    for version in published_labels:
        if not re.fullmatch(MINOR, version):
            raise SourceError(f"Unrecognized EKS release: {version!r}")
    versions = []
    for version in sorted(published_labels, key=version_key):
        aws = official.get(version, {})
        api = archive.get(version, {})
        release_date = aws.get("releaseDate") or reported_date(api.get("releaseDate"), optional=True)
        if not release_date or release_date > as_of:
            continue
        support_end = aws.get("standardSupportEnd") or reported_date(api.get("eolFrom"), optional=True)
        extended_end = aws.get("extendedSupportEnd") or reported_date(api.get("eoesFrom"), optional=True)
        if not support_end:
            raise SourceError(f"No standard-support end metadata is published for EKS {version}")
        versions.append({
            "version": version,
            "platformVersion": builds.get(version),
            "releaseDate": release_date,
            "standardSupportEnd": support_end,
            "extendedSupportEnd": extended_end,
        })
    if not versions:
        raise SourceError("No published EKS versions with lifecycle dates")
    return versions
