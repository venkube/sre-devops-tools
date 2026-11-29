"""Extract published compatibility evidence from official Markdown sources."""

import re

from .parsing import MINOR as NUMERIC_MINOR, minor_key, version_key


MINOR = rf"v?{NUMERIC_MINOR}"
MINOR_LINE = rf"{MINOR}(?:\.x)?"
PATCH = rf"{MINOR}\.\d+"
KUBERNETES_RANGE = re.compile(
    rf"{MINOR_LINE}(?:\+|\s*[-–]\s*{MINOR_LINE})?"
)
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def _section(document, title):
    lines = document.splitlines()
    matches = [
        (index, len(match[1]))
        for index, line in enumerate(lines)
        if (match := HEADING.fullmatch(line)) and match[2].casefold() == title.casefold()
    ]
    if len(matches) != 1:
        raise ValueError(f"expected one Markdown heading for {title!r}")

    start, depth = matches[0]
    for end in range(start + 1, len(lines)):
        heading = HEADING.fullmatch(lines[end])
        if heading and len(heading[1]) <= depth:
            return lines[start + 1 : end]
    return lines[start + 1 :]


def _cells(line):
    return [part.strip() for part in line.strip().strip("|").split("|")]


def _table(section, first_column):
    headers = [
        (index, _cells(line))
        for index, line in enumerate(section)
        if "|" in line and _cells(line)[0] == first_column
    ]
    if len(headers) != 1:
        raise ValueError(f"expected one Markdown table starting with {first_column!r}")
    start, header = headers[0]
    divider = _cells(section[start + 1]) if start + 1 < len(section) else []
    if len(divider) != len(header) or not all(
        re.fullmatch(r":?-{3,}:?", cell) for cell in divider
    ):
        raise ValueError(f"invalid divider in {first_column!r} table")

    rows = []
    for line in section[start + 2 :]:
        if "|" not in line:
            break
        row = _cells(line)
        if len(row) != len(header) or not all(row):
            raise ValueError(f"malformed row in {first_column!r} table")
        rows.append(row)
    if not rows:
        raise ValueError(f"no rows in {first_column!r} table")
    return header, rows


def _record(line, metadata, kubernetes_range, evidence_url, commit, caveat=None):
    return {
        "line": line,
        "latest": metadata.get("latest"),
        "releaseDate": metadata.get("releaseDate"),
        "eolDate": metadata.get("eolDate"),
        "lifecycle": metadata.get("lifecycle", "unknown"),
        "kubernetesRange": kubernetes_range,
        "claim": "stated" if kubernetes_range else "needs-review",
        "evidenceUrl": evidence_url,
        "sourceCommit": commit,
        "reviewDate": None,
        "caveat": caveat,
    }


def _metrics_server(document, metadata, evidence_url, commit):
    section = _section(document, "Compatibility Matrix")
    header, rows = _table(section, "Metrics Server")
    if header != ["Metrics Server", "Metrics API group/version", "Supported Kubernetes version"]:
        raise ValueError("unexpected Metrics Server compatibility columns")
    records = []
    found = set()
    for line, _, published_range in rows:
        if not re.fullmatch(MINOR_LINE, line) or (release := minor_key(line)) in found:
            raise ValueError(f"unexpected or duplicate Metrics Server release line {line!r}")
        found.add(release)
        kubernetes_range = published_range.removeprefix("*").strip()
        if not KUBERNETES_RANGE.fullmatch(kubernetes_range):
            raise ValueError(f"unexpected Metrics Server Kubernetes range {published_range!r}")
        caveat = None
        if published_range.startswith("*"):
            if not any(
                "versions lower than v1.16" in line
                and "--authorization-always-allow-paths=/livez,/readyz" in line
                for line in section
            ):
                raise ValueError("unrecognized Metrics Server compatibility footnote")
            caveat = (
                "Upstream requires --authorization-always-allow-paths=/livez,/readyz "
                "for Kubernetes versions below v1.16."
            )
        if release in metadata:
            records.append(
                _record(line, metadata[release], kubernetes_range, evidence_url, commit, caveat)
            )
    for release, details in metadata.items():
        if release not in found:
            records.append(
                _record(
                    release, details, None, evidence_url, commit,
                    "The upstream table does not list a Kubernetes range for this release line.",
                )
            )
    if not any(record["kubernetesRange"] for record in records):
        raise ValueError("Metrics Server table contains no published release metadata")
    return records


def _external_dns_release_group(label):
    part = rf"(?P<operator>[≤≥]|<=|>=)\s*(?P<version>{MINOR_LINE})"
    low = None
    high = None
    for clause in label.split(" and "):
        match = re.fullmatch(part, clause)
        if not match:
            raise ValueError(f"unexpected ExternalDNS release boundary {label!r}")
        version = version_key(minor_key(match["version"]))
        if match["operator"] in (">=", "≥") and low is None:
            low = version
        elif match["operator"] in ("<=", "≤") and high is None:
            high = version
        else:
            raise ValueError(f"duplicate ExternalDNS release boundary {label!r}")
    if low is not None and high is not None and low > high:
        raise ValueError(f"reversed ExternalDNS release boundaries {label!r}")
    return low, high


def _external_dns_kubernetes_range(label):
    if not label.startswith("Kubernetes "):
        raise ValueError(f"unexpected ExternalDNS Kubernetes label {label!r}")
    expression = label.removeprefix("Kubernetes ")
    if KUBERNETES_RANGE.fullmatch(expression):
        return expression
    exact_list = expression.split(" and ")
    if len(exact_list) > 1 and all(re.fullmatch(MINOR, part) for part in exact_list):
        return " or ".join(exact_list)
    lower = rf"(?:>=|≥)\s*{MINOR}"
    upper = rf"(?:<=|≤)\s*{MINOR}"
    if re.fullmatch(rf"(?:{lower}(?: and {upper})?|{upper})", expression):
        return expression
    raise ValueError(f"unexpected ExternalDNS Kubernetes range {label!r}")


def _external_dns(document, metadata, evidence_url, commit):
    section = _section(document, "Kubernetes version compatibility")
    header, rows = _table(section, "ExternalDNS")
    if len(header) < 2 or len(set(header)) != len(header):
        raise ValueError("unexpected ExternalDNS release columns")
    groups = [_external_dns_release_group(label) for label in header[1:]]
    ranges = [[] for group in groups]
    seen = set()
    for label, *cells in rows:
        kubernetes_range = _external_dns_kubernetes_range(label)
        if kubernetes_range in seen:
            raise ValueError(f"duplicate ExternalDNS Kubernetes row {label!r}")
        seen.add(kubernetes_range)
        for column, status in enumerate(cells):
            if status == ":white_check_mark:":
                ranges[column].append(kubernetes_range)
            elif status != ":x:":
                raise ValueError(f"unexpected ExternalDNS status {status!r}")

    records = []
    for release, details in metadata.items():
        key = version_key(release)
        matching = [
            clauses
            for (low, high), clauses in zip(groups, ranges)
            if (low is None or key >= low) and (high is None or key <= high)
        ]
        if len(matching) > 1:
            raise ValueError(f"overlapping ExternalDNS compatibility columns for {release}")
        published_range = " or ".join(matching[0]) if matching and matching[0] else None
        caveat = (
            "Upstream publishes compatibility by grouped ExternalDNS release lines."
            if published_range else "The upstream table provides no matching compatibility claim."
        )
        records.append(_record(release, details, published_range, evidence_url, commit, caveat))
    if not any(record["kubernetesRange"] for record in records):
        raise ValueError("ExternalDNS table contains no compatibility for published release lines")
    return records


def _kube_state_metrics(document, metadata, evidence_url, commit):
    section = _section(document, "Compatibility matrix")
    header, rows = _table(section, "kube-state-metrics")
    if header != ["kube-state-metrics", "Kubernetes client-go Version"]:
        raise ValueError("unexpected kube-state-metrics compatibility columns")
    latest_only = "will only support the latest release" in " ".join(section).casefold()
    latest_release = max(
        (details["latest"] for details in metadata.values()), key=version_key, default=None
    )
    records = []
    found = set()
    for raw_line, kubernetes in rows:
        line = raw_line.strip("*")
        if not re.fullmatch(MINOR, kubernetes):
            raise ValueError(f"unexpected kube-state-metrics Kubernetes version {kubernetes!r}")
        if line == "main":
            continue
        if not re.fullmatch(PATCH, line) or (release := minor_key(line)) in found:
            raise ValueError(f"unexpected or duplicate kube-state-metrics release {line!r}")
        found.add(release)
        if release not in metadata:
            continue
        details = metadata[release].copy()
        if latest_only and latest_release:
            details["lifecycle"] = "active" if details["latest"] == latest_release else "end-of-life"
        records.append(
            _record(
                line, details, None, evidence_url, commit,
                f"Upstream lists client-go {kubernetes} for {line} and "
                "treats additional compatibility as best effort.",
            )
        )
    if not records:
        raise ValueError("kube-state-metrics table contains no published release metadata")
    for release, details in metadata.items():
        if release not in found:
            if latest_only and latest_release:
                details = {
                    **details,
                    "lifecycle": "active" if details["latest"] == latest_release else "end-of-life",
                }
            records.append(
                _record(
                    release, details, None, evidence_url, commit,
                    "The upstream table has no client-go entry for this release line.",
                )
            )
    return records


def _aws_load_balancer_controller(document, metadata, evidence_url, commit):
    section = _section(document, "Supported Kubernetes versions")
    rules = []
    for line in section:
        if not line.strip():
            continue
        match = re.fullmatch(
            rf"\s*[-*]\s+AWS Load Balancer Controller (?P<start>{PATCH})"
            rf"(?:(?:\s*~\s*(?P<end>{PATCH}))|(?P<open>\+))?"
            r" requires Kubernetes (?P<kubernetes>.+?)\s*",
            line,
        )
        if not match or not KUBERNETES_RANGE.fullmatch(match["kubernetes"]):
            raise ValueError(f"unexpected AWS Load Balancer Controller rule {line!r}")
        low = version_key(match["start"])
        high = (
            version_key(match["end"]) if match["end"] else None if match["open"] else low
        )
        if (high is not None and low > high) or any(low == rule[0] for rule in rules):
            raise ValueError(f"invalid AWS Load Balancer Controller boundary in {line!r}")
        rules.append((low, high, match["kubernetes"], match["start"]))
    if not rules:
        raise ValueError("no AWS Load Balancer Controller compatibility rules")

    records = []
    for release, details in metadata.items():
        patch = version_key(details["latest"])
        matching = [
            rule
            for rule in rules
            if patch >= rule[0] and (rule[1] is None or patch <= rule[1])
        ]
        # Upstream documents cumulative rules at v2.4.0+ and v2.5.0+.
        # The later boundary supersedes the earlier requirement.
        rule = max(matching, key=lambda item: item[0], default=None)
        kubernetes_range = rule[2] if rule else None
        caveat = (
            f"The upstream requirement applies to the recorded patch and starts at controller {rule[3]}."
            if rule else "The upstream installation guide does not cover the recorded patch."
        )
        records.append(_record(release, details, kubernetes_range, evidence_url, commit, caveat))
    if not any(record["kubernetesRange"] for record in records):
        raise ValueError("AWS Load Balancer Controller rules cover no published release lines")
    return records


PARSERS = {
    "metrics-server": _metrics_server,
    "external-dns": _external_dns,
    "kube-state-metrics": _kube_state_metrics,
    "aws-load-balancer-controller": _aws_load_balancer_controller,
}


def parse_markdown_records(adapter, document, metadata, evidence_url, commit):
    """Return release records, failing visibly if the documented format changes."""
    if adapter not in PARSERS:
        raise ValueError(f"unknown Markdown adapter {adapter!r}")
    try:
        return PARSERS[adapter](document, metadata, evidence_url, commit)
    except ValueError as error:
        raise ValueError(f"{adapter} source {evidence_url}: {error}") from error
