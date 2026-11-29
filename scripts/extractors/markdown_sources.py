"""Extract published compatibility evidence from official Markdown sources."""

import re

from .parsing import MINOR as NUMERIC_MINOR, minor_key, reported_date, version_key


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


def _table(section, first_column, *, optional_columns=()):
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
        if len(row) != len(header) or any(
            not cell and header[index] not in optional_columns for index, cell in enumerate(row)
        ):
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
    states_cluster_support = bool(re.search(
        r"The supported Kubernetes cluster version is determined by\s+(?:\[\x60client-go\x60\]|\x60client-go\x60)",
        document,
    ))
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
        if states_cluster_support:
            if version_key(line) > version_key(details["latest"]):
                continue
            details["latest"] = line
            records.append(_record(
                line, details, kubernetes, evidence_url, commit,
                f"Upstream determines the supported Kubernetes version by client-go. "
                f"This mapping applies to the listed kube-state-metrics patch {line}.",
            ))
            continue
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


def _documented_releases(rows, metadata, evidence_url, commit):
    claims = {}
    for label, evidence in rows:
        if not re.fullmatch(rf"(?:{MINOR_LINE}|{PATCH})", label):
            raise ValueError(f"unexpected release label {label!r}")
        key = label.removeprefix("v").removesuffix(".x")
        if key in claims:
            raise ValueError(f"duplicate release label {label!r}")
        claims[key] = evidence

    records = []
    for line, details in metadata.items():
        patch = details["latest"].removeprefix("v")
        evidence = claims.get(patch, claims.get(line))
        if evidence is None:
            continue
        record = _record(line, details, None, evidence_url, commit)
        record.update(evidence)
        record["kubernetesRange"] = (
            record.get("statedKubernetesRange") or record.get("testedKubernetesRange")
        )
        records.append(record)
    if not records:
        raise ValueError("compatibility table covers no published releases")
    return records


def _envoy_gateway(document, metadata, evidence_url, commit):
    if "the Kubernetes column, which lists a range of tested versions" not in document:
        raise ValueError("missing Envoy Gateway Kubernetes testing statement")
    header, rows = _table(
        document.splitlines(), "Envoy Gateway version", optional_columns=("Rate Limit version",)
    )
    if header != [
        "Envoy Gateway version", "Envoy Proxy version", "Rate Limit version",
        "Gateway API version", "Kubernetes version", "End of Life",
    ]:
        raise ValueError("unexpected Envoy Gateway compatibility columns")
    evidence = []
    for label, _, _, _, kubernetes, end in rows:
        if label == "latest":
            continue
        versions = re.split(r",\s*", kubernetes)
        if not all(re.fullmatch(MINOR, version) for version in versions):
            raise ValueError(f"unexpected Envoy Gateway Kubernetes versions {kubernetes!r}")
        evidence.append((label, {
            "claim": "tested",
            "testedKubernetesRange": " or ".join(versions),
            "eolDate": reported_date(end.replace("/", "-")),
        }))
    return _documented_releases(evidence, metadata, evidence_url, commit)


def _external_secrets(document, metadata, evidence_url, commit):
    header, rows = _table(_section(document, "Supported Versions"), "ESO Version")
    if header != ["ESO Version", "Kubernetes Version", "Release Date", "End of Life"]:
        raise ValueError("unexpected External Secrets Operator compatibility columns")
    evidence = []
    for label, kubernetes, _, end in rows:
        kubernetes = kubernetes.replace("→", "-")
        if not KUBERNETES_RANGE.fullmatch(kubernetes):
            raise ValueError(f"unexpected External Secrets Operator Kubernetes range {kubernetes!r}")
        lifecycle = (
            {"lifecycle": "active"} if end == "Next release" else {"eolDate": reported_date(end)}
        )
        evidence.append((label, {
            "claim": "stated", "statedKubernetesRange": kubernetes, **lifecycle,
        }))
    return _documented_releases(evidence, metadata, evidence_url, commit)


def _opentelemetry_operator(document, metadata, evidence_url, commit):
    header, rows = _table(_section(document, "Compatibility matrix"), "OpenTelemetry Operator")
    if header != ["OpenTelemetry Operator", "Kubernetes", "Cert-Manager", "Prometheus-Operator"]:
        raise ValueError("unexpected OpenTelemetry Operator compatibility columns")
    evidence = []
    for label, kubernetes, _, _ in rows:
        if kubernetes == "N/A" and re.fullmatch(rf"{PATCH} - N/A", label):
            continue
        if not re.fullmatch(PATCH, label):
            raise ValueError(f"expected an exact OpenTelemetry Operator patch, got {label!r}")
        match = re.fullmatch(rf"({MINOR}) to ({MINOR})", kubernetes)
        if not match:
            raise ValueError(f"unexpected OpenTelemetry Operator Kubernetes range {kubernetes!r}")
        evidence.append((label, {
            "claim": "stated", "statedKubernetesRange": f"{match[1]} - {match[2]}",
        }))
    return _documented_releases(evidence, metadata, evidence_url, commit)


def _velero(document, metadata, evidence_url, commit):
    header, rows = _table(_section(document, "Velero compatibility matrix"), "Velero version")
    if header != [
        "Velero version", "Expected Kubernetes version compatibility", "Tested on Kubernetes version",
    ]:
        raise ValueError("unexpected Velero compatibility columns")
    evidence = []
    for label, expected, tested in rows:
        versions = re.split(r",\s*(?:and\s+)?|\s+and\s+", tested)
        if not all(re.fullmatch(PATCH, version) for version in versions):
            raise ValueError(f"unexpected Velero tested Kubernetes patches {tested!r}")
        expected = re.sub(rf"^({MINOR})-latest$", r"\1+", expected)
        if not KUBERNETES_RANGE.fullmatch(expected):
            raise ValueError(f"unexpected Velero expected Kubernetes range {expected!r}")
        evidence.append((label, {
            "claim": "tested",
            "testedKubernetesRange": " or ".join(versions),
            "statedKubernetesRange": expected,
            "caveat": "Upstream tests specific Kubernetes patches. The EKS minor view uses the expected compatibility range.",
        }))
    return _documented_releases(evidence, metadata, evidence_url, commit)


def _kube_prometheus(document, metadata, evidence_url, commit):
    section = _section(document, "Compatibility")
    if "we test against these versions in their respective branches" not in " ".join(section):
        raise ValueError("missing kube-prometheus compatibility testing statement")
    header, rows = _table(section, "kube-prometheus stack")
    versions = []
    for column in header[1:]:
        match = re.fullmatch(rf"Kubernetes ({MINOR})", column)
        if not match or match[1] in versions:
            raise ValueError(f"unexpected kube-prometheus compatibility column {column!r}")
        versions.append(match[1])
    evidence = []
    for label, *cells in rows:
        if re.match(r"\[\x60main\x60\]", label):
            continue
        match = re.fullmatch(rf"\[\x60release-({MINOR})\x60\]\(https://[^)]+\)", label)
        if not match or any(cell not in {"✔", "✗", "x"} for cell in cells):
            raise ValueError(f"unexpected kube-prometheus compatibility row {label!r}")
        tested = [version for version, cell in zip(versions, cells) if cell == "✔"]
        if tested:
            evidence.append((match[1], {
                "claim": "tested", "testedKubernetesRange": " or ".join(tested),
            }))
    return _documented_releases(evidence, metadata, evidence_url, commit)


def _cloudnative_pg(document, metadata, evidence_url, commit):
    current_header, current_rows = _table(
        _section(document, "Support status of CloudNativePG releases"),
        "Version",
        optional_columns=("Release date", "End of life", "Supported Kubernetes versions",
                          "Tested, but not supported"),
    )
    old_header, old_rows = _table(_section(document, "Old releases"), "Version")
    if current_header != [
        "Version", "Currently supported", "Release date", "End of life",
        "Supported Kubernetes versions", "Tested, but not supported", "Supported Postgres versions",
    ] or old_header != ["Version", "Release date", "End of life", "Supported Kubernetes versions"]:
        raise ValueError("unexpected CloudNativePG compatibility columns")

    evidence = []
    for label, status, _, _, supported, _, _ in current_rows:
        if label == "main" or status == "No, preview (RC)":
            continue
        if status != "Yes":
            raise ValueError(f"unexpected CloudNativePG release status {status!r}")
        evidence.append((label, supported, {"lifecycle": "active"}))
    for label, _, end, supported in old_rows:
        evidence.append((label, supported, {"eolDate": reported_date(end)}))

    claims = []
    for label, supported, lifecycle in evidence:
        versions = re.split(r",\s*", supported)
        if not all(re.fullmatch(MINOR, item) for item in versions):
            raise ValueError(f"unexpected CloudNativePG Kubernetes versions {supported!r}")
        claims.append((label, {
            "claim": "stated", "statedKubernetesRange": " or ".join(versions),
            "caveat": "Upstream support applies to standard Kubernetes. Validate your EKS setup before upgrading.",
            **lifecycle,
        }))
    return _documented_releases(claims, metadata, evidence_url, commit)


def kyverno_compatibility(document):
    """Read the release named in this revision of Kyverno's patch support schedule."""
    labels = {}
    for line in document.splitlines():
        if not line.startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) == 2 and cells[0] in {
            "**Supported Release:**", "**Latest Release:**", "**Kubernetes Versions Supported:**",
        }:
            labels[cells[0]] = cells[1]
    if not labels:
        return None
    release = labels.get("**Supported Release:**", labels.get("**Latest Release:**", ""))
    match = re.fullmatch(rf"({MINOR}) \(released: [^)]+\)", release)
    kubernetes = labels.get("**Kubernetes Versions Supported:**", "")
    if not match or not KUBERNETES_RANGE.fullmatch(kubernetes):
        raise ValueError("unexpected Kyverno patch support schedule")
    return minor_key(match[1]), kubernetes


def parse_kyverno_archive(document, metadata, evidence_url, commit):
    header, rows = _table(_section(document, "Compatibility Matrix"), "Kyverno Version")
    if header != ["Kyverno Version", "Kubernetes Min", "Kubernetes Max"]:
        raise ValueError("unexpected Kyverno archive columns")
    evidence = []
    for label, minimum, maximum in rows:
        if not re.fullmatch(MINOR_LINE, label) or not all(
            re.fullmatch(MINOR, bound) for bound in (minimum, maximum)
        ):
            raise ValueError(f"unexpected archived Kyverno row {label!r}")
        evidence.append((label, {
            "claim": "stated", "statedKubernetesRange": f"{minimum} - {maximum}",
            "lifecycle": "end-of-life",
        }))
    return _documented_releases(evidence, metadata, evidence_url, commit)


def flux_compatibility(document):
    """Keep each published Flux requirement scoped to its listed Kubernetes minor."""
    _, phrase, after = document.partition("compatible with the following Kubernetes versions")
    if not phrase:
        return None
    header, rows = _table(after.splitlines(), "Kubernetes version")
    if header != ["Kubernetes version", "Minimum required"]:
        raise ValueError("unexpected Flux compatibility columns")
    constraints = {}
    for raw_minor, raw_minimum in rows:
        minor = raw_minor.strip("\x60")
        minimum = re.fullmatch(rf">=\s*({PATCH})", raw_minimum.strip("\x60"))
        if not re.fullmatch(MINOR, minor) or not minimum or minor in constraints:
            raise ValueError(f"unexpected Flux compatibility row {raw_minor!r}: {raw_minimum!r}")
        major, minor_number = version_key(minor)
        published_minimum = version_key(minimum[1])
        if published_minimum[:2] > (major, minor_number):
            raise ValueError(f"Flux minimum {minimum[1]!r} exceeds its listed minor {minor!r}")
        # Some rows name an earlier minimum. The listed minor still scopes that row.
        if published_minimum <= (major, minor_number, 0):
            constraints[minor] = minor
        else:
            constraints[minor] = f">= {minimum[1]} and < {major}.{minor_number + 1}"
    return " or ".join(constraints.values())


PARSERS = {
    "metrics-server": _metrics_server,
    "external-dns": _external_dns,
    "kube-state-metrics": _kube_state_metrics,
    "aws-load-balancer-controller": _aws_load_balancer_controller,
    "envoy-gateway": _envoy_gateway,
    "external-secrets": _external_secrets,
    "opentelemetry-operator": _opentelemetry_operator,
    "velero": _velero,
    "kube-prometheus": _kube_prometheus,
    "cloudnative-pg": _cloudnative_pg,
}


def parse_markdown_records(adapter, document, metadata, evidence_url, commit):
    """Return release records, failing visibly if the documented format changes."""
    if adapter not in PARSERS:
        raise ValueError(f"unknown Markdown adapter {adapter!r}")
    try:
        return PARSERS[adapter](document, metadata, evidence_url, commit)
    except ValueError as error:
        raise ValueError(f"{adapter} source {evidence_url}: {error}") from error
