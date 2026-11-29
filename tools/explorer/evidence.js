export const SNAPSHOT_CAVEAT = "Generated snapshot—not deployment approval.";
export const OLDEST_CAVEAT = "Oldest means the oldest recorded compatible line—not a guaranteed support minimum.";

export const claims = {
    tested: "Explicitly tested",
    stated: "Stated support",
    "needs-review": "Needs review",
};

export const lifecycles = {
    active: "Active",
    "end-of-life": "End-of-life (EOL)",
    unknown: "Unknown lifecycle",
};

export const phases = {
    standard: "Standard support",
    extended: "Extended support",
    "end-of-support": "End of support",
};

export function evidenceClaim(release, version) {
    const claim = release?.compatibility?.[version];
    return claim === "tested" || claim === "stated" ? claim : "needs-review";
}

export function recordedBounds(component, version) {
    const matches = component.releaseCycles.filter(
        (release) => evidenceClaim(release, version) !== "needs-review",
    );
    return { newest: matches[0], oldest: matches.at(-1) };
}

export function releaseValue(release) {
    return release?.latest || release?.line;
}

export function releaseLifecycle(release) {
    return lifecycles[release?.lifecycle] || lifecycles.unknown;
}

export function scopedEvidence(release, version) {
    const override = release?.overrides?.[version];
    return {
        claim: evidenceClaim(release, version),
        url: override?.evidenceUrl ?? release?.evidenceUrl,
        reviewDate: override?.reviewDate ?? release?.reviewDate,
        caveat: override?.caveat ?? release?.caveat,
        rationale: override?.rationale,
        isOverride: Boolean(override),
        sourceCommit: override ? null : release?.sourceCommit,
    };
}

export function publicUrl(value) {
    if (!value) return null;
    try {
        const url = new URL(value);
        if (["https:", "http:"].includes(url.protocol) && !url.username && !url.password) {
            return url.href;
        }
    } catch {
        // Invalid public URLs cannot be opened.
    }
    return null;
}

export function compareMatches(current, target) {
    if (!current && !target) return "Needs review for both";
    if (!current) return "Published match at target";
    if (!target) return "Needs review for target";
    if (current.line !== target.line || releaseValue(current) !== releaseValue(target)) {
        return "Matching release differs";
    }
    return "Same matching release";
}
