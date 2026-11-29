"""Version, range, and validation rules for compatibility snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import ipaddress
import re
from urllib.parse import urlsplit


SCHEMA_VERSION = 1
MAX_RELEASE_LINES = 8
MAX_KARPENTER_ARCHIVE_LINES = 4
CLAIMS = {"tested", "stated", "needs-review"}
LIFECYCLES = {"active", "end-of-life", "unknown"}
EKS_VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")
IDENTIFIER = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z", re.I)
RELEASE = re.compile(r"(?<![\d.])(\d+(?:\.\d+){1,2})(?!\d|\.\d)")
IDENTIFIERS = r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
VERSION = rf"v?\d+\.\d+(?:\.(?:\d+|[xX*]))?(?:-{IDENTIFIERS})?(?:\+{IDENTIFIERS})?"
INTERVAL = re.compile(rf"({VERSION})\s*(?:\s-\s|–|—|→|\.\.|\bto\b)\s*({VERSION})\Z", re.I)
NUMERIC_VERSION = r"v?\d+\.\d+(?:\.(?:\d+|[xX*]))?"
COMPACT_INTERVAL = re.compile(rf"({NUMERIC_VERSION})\s*-\s*({NUMERIC_VERSION})\Z", re.I)
COMPARATOR = re.compile(rf"\s*(>=|<=|>|<|==|=)?\s*({VERSION})(\+)?", re.I)


class MatrixError(ValueError):
    """Invalid configuration, upstream data, or snapshot."""


def version_key(label: str) -> tuple:
    """Sort source labels numerically without discarding build or prerelease labels."""
    if not isinstance(label, str):
        raise MatrixError("version label must be a string")
    match = RELEASE.search(label)
    if not match:
        raise MatrixError(f"version label has no major/minor version: {label!r}")
    numbers = tuple(int(number) for number in match[1].split("."))
    numbers += (0,) * (3 - len(numbers))
    suffix = re.sub(r"^\.[xX*](?!\w)", "", label[match.end():]).lstrip()
    prerelease = suffix.startswith("-") and not suffix.lower().startswith("-eksbuild.")
    pre, _, build = suffix.partition("+")
    stage = 0 if prerelease else 1

    def natural(value: str, semver: bool = False) -> tuple:
        if semver:
            return tuple((0, int(part)) if part.isdigit() else (1, part.lower()) for part in value.split("."))
        return tuple((0, int(part)) if part.isdigit() else (1, part.lower())
                     for part in re.findall(r"\d+|[^\d]+", value))

    if prerelease:
        return numbers, stage, natural(pre[1:], True), (), natural(build)
    return numbers, stage, (), natural(pre), natural(build)


@dataclass(frozen=True)
class RangeVersion:
    numbers: tuple[int, ...]
    qualifier: tuple | None = None

    @classmethod
    def parse(cls, value: str) -> RangeVersion:
        numeric, has_suffix, rest = value.lstrip("vV").partition("-")
        numeric, has_build, build = numeric.partition("+")
        parts = tuple(int(part) for part in numeric.split(".") if part.lower() not in {"x", "*"})
        qualifier = None
        if has_suffix or has_build:
            qualifier = version_key(numeric + ("-" + rest if has_suffix else "+" + build))[1:]
        return cls(parts, qualifier)

    def sort_key(self) -> tuple:
        return self.numbers, self.qualifier or (1, (), (), ())


@dataclass(frozen=True)
class RangeClause:
    operation: str
    bound: RangeVersion

    def matches(self, candidate: RangeVersion) -> bool:
        precision = len(self.bound.numbers)
        compare = candidate.numbers[:precision]
        overlap = min(len(compare), precision)
        partial = compare[:overlap] == self.bound.numbers[:overlap]
        if partial and len(compare) < precision:
            # The published EKS minor covers unspecified patch versions.
            return (
                self.operation == ">="
                and self.bound.numbers[overlap:] == (0,)
                and self.bound.qualifier is None
            )
        if compare == self.bound.numbers and self.bound.qualifier is not None:
            # An unqualified minor is no evidence for a particular prerelease or build.
            if candidate.qualifier is None and len(candidate.numbers) < 3:
                return False
            qualifier = candidate.qualifier or (1, (), (), ())
            result = (qualifier > self.bound.qualifier) - (qualifier < self.bound.qualifier)
        elif compare == self.bound.numbers and precision == 3 and candidate.qualifier is not None:
            # A stable patch sorts after its prereleases. Build metadata is not a prerelease.
            result = candidate.qualifier[0] - 1
        else:
            result = (compare > self.bound.numbers) - (compare < self.bound.numbers)
        return {"=": result == 0, ">=": result >= 0, "<=": result <= 0, ">": result > 0, "<": result < 0}[self.operation]

    def boundary_key(self) -> tuple:
        if len(self.bound.numbers) == 3:
            return self.bound.sort_key()
        # An inclusive minor upper bound extends through every patch in that minor.
        edge = float("inf") if self.operation in {">", "<="} else -1
        return self.bound.numbers + (edge,), self.bound.sort_key()[1]


@dataclass(frozen=True)
class KubernetesRange:
    alternatives: tuple[tuple[RangeClause, ...], ...]

    def matches(self, version: str) -> bool:
        if not isinstance(version, str) or not re.fullmatch(VERSION, version, re.I):
            raise MatrixError(f"invalid Kubernetes version: {version!r}")
        candidate = RangeVersion.parse(version)
        return any(all(clause.matches(candidate) for clause in group) for group in self.alternatives)


def parse_range(label: str) -> KubernetesRange:
    """Parse exact minors, inclusive intervals, comparator ranges and explicit alternatives."""
    if not isinstance(label, str) or not label.strip():
        raise MatrixError(f"invalid Kubernetes range: {label!r}")
    normalized = label.strip().replace("≥", ">=").replace("≤", "<=")
    normalized = re.sub(r"\s+and\s+(?=[<>])", " ", normalized, flags=re.I)
    alternatives = []
    for group in re.split(r"\s*(?:\|\||\bor\b)\s*", normalized, flags=re.I):
        parts = [part.strip() for part in group.split(",")]
        if len(parts) > 1 and not all(re.match(r"[<>]", part) for part in parts):
            alternatives.extend(_parse_range_group(part, label) for part in parts)
        else:
            alternatives.append(_parse_range_group(" ".join(parts), label))
    return KubernetesRange(tuple(alternatives))


def _parse_range_group(expression: str, original: str) -> tuple[RangeClause, ...]:
    interval = INTERVAL.fullmatch(expression) or COMPACT_INTERVAL.fullmatch(expression)
    if interval:
        low, high = sorted((RangeVersion.parse(interval[1]), RangeVersion.parse(interval[2])), key=RangeVersion.sort_key)
        return RangeClause(">=", low), RangeClause("<=", high)
    clauses = []
    position = 0
    while position < len(expression):
        match = COMPARATOR.match(expression, position)
        if not match or (clauses and not match[1]) or (match[1] and match[3]):
            raise MatrixError(f"invalid Kubernetes range: {original!r}")
        operation = match[1] or (">=" if match[3] else "=")
        clauses.append(RangeClause("=" if operation == "==" else operation, RangeVersion.parse(match[2])))
        position = match.end()
    if not clauses or (len(clauses) > 1 and any(clause.operation == "=" for clause in clauses)):
        raise MatrixError(f"invalid Kubernetes range: {original!r}")
    lowers = [clause for clause in clauses if clause.operation in {">", ">="}]
    uppers = [clause for clause in clauses if clause.operation in {"<", "<="}]
    for lower in lowers:
        for upper in uppers:
            low, high = lower.boundary_key(), upper.boundary_key()
            if low > high or (low == high and (lower.operation == ">" or upper.operation == "<")):
                raise MatrixError(f"contradictory Kubernetes range: {original!r}")
    return tuple(clauses)


def range_matches(label: str, version: str) -> bool:
    return parse_range(label).matches(version)


def require_object(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise MatrixError(f"{label} must be an object")
    return value


def require_list(value, label: str) -> list:
    if not isinstance(value, list):
        raise MatrixError(f"{label} must be an array")
    return value


def require_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MatrixError(f"{label} must be a nonempty string")
    return value


def require_enum(value, choices: set, label: str) -> str:
    if not isinstance(value, str) or value not in choices:
        raise MatrixError(f"{label} must be one of {', '.join(sorted(choices))}")
    return value


def require_eks_version(value, label: str) -> str:
    if not isinstance(value, str) or not EKS_VERSION.fullmatch(value):
        raise MatrixError(f"{label} must be a Kubernetes major.minor version")
    return value


def require_date(value, label: str, *, optional: bool = False) -> date | None:
    if value is None and optional:
        return None
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise MatrixError(f"{label} must be a date in YYYY-MM-DD format") from error
    if parsed.isoformat() != value:
        raise MatrixError(f"{label} must be a date in YYYY-MM-DD format")
    return parsed


def require_timestamp(value, label: str) -> datetime:
    value = require_text(value, label)
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", value):
        raise MatrixError(f"{label} must be an ISO 8601 UTC timestamp ending in Z")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as error:
        raise MatrixError(f"{label} is not a valid UTC timestamp") from error


def require_url(value, label: str) -> str:
    value = require_text(value, label)
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise MatrixError(f"{label} must be a public HTTP(S) URL") from error
    if (parsed.scheme not in {"https", "http"} or not host or parsed.username is not None
            or parsed.password is not None or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value
            or port == 0):
        raise MatrixError(f"{label} must be a public HTTP(S) URL")
    try:
        is_public = ipaddress.ip_address(host).is_global
    except ValueError:
        host = host.lower().rstrip(".")
        is_public = bool(re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9][a-z0-9-]*", host))
        is_public = is_public and not host.endswith((".localhost", ".local", ".internal", ".invalid", ".test"))
    if not is_public:
        raise MatrixError(f"{label} must be a public HTTP(S) URL")
    return value


def validate_source(source, label: str) -> None:
    source = require_object(source, label)
    require_text(source.get("name"), f"{label}.name")
    require_url(source.get("url"), f"{label}.url")


def validate_override(override, label: str) -> None:
    override = require_object(override, label)
    require_enum(override.get("claim"), CLAIMS, f"{label}.claim")
    require_text(override.get("rationale"), f"{label}.rationale")
    require_url(override.get("evidenceUrl"), f"{label}.evidenceUrl")
    require_date(override.get("reviewDate"), f"{label}.reviewDate")
    require_text(override.get("caveat"), f"{label}.caveat")


def eks_phase(record: dict, as_of: date) -> str:
    standard = require_date(record.get("standardSupportEnd"), "standardSupportEnd")
    extended = require_date(record.get("extendedSupportEnd"), "extendedSupportEnd", optional=True)
    if as_of < standard:
        return "standard"
    if extended is not None and as_of < extended:
        return "extended"
    return "end-of-support"


def release_lifecycle(eol_date: str | None, fallback: str, as_of: date) -> str:
    end = require_date(eol_date, "eolDate", optional=True)
    if end is None:
        return require_enum(fallback, LIFECYCLES, "lifecycle")
    return "end-of-life" if as_of >= end else "active"


def timestamp_at(now: datetime | None = None) -> str:
    timestamp = now or datetime.now(timezone.utc)
    if timestamp.utcoffset() is None:
        raise MatrixError("now must include a timezone")
    return timestamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
