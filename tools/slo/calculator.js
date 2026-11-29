const TARGET_DECIMALS = 6;
const TIME_DECIMALS = 9;
const FRACTION_DECIMALS = TARGET_DECIMALS + 2;
const TARGET_SCALE = 10n ** BigInt(FRACTION_DECIMALS);
const TIME_SCALE = 10n ** BigInt(TIME_DECIMALS);
const MAX_WHOLE = BigInt(Number.MAX_SAFE_INTEGER);
const MAX_SECONDS = MAX_WHOLE * TIME_SCALE;

const LABELS = {
    time: { total: "Window duration", used: "Downtime used", observed: "Observed time" },
    requests: { total: "Total requests", used: "Bad requests", observed: "Observed requests" },
};

function invalid(field, message) {
    const error = new RangeError(message);
    error.field = field;
    return error;
}

function decimalUnits(input, places, maximum, field, message) {
    const match = typeof input === "string" && /^(?:(\d+)(?:\.(\d+))?|\.(\d+))$/.exec(input.trim());
    if (!match) throw invalid(field, message);
    const fraction = match[2] ?? match[3] ?? "";
    if (fraction.length > places) throw invalid(field, message);

    const digits = ((match[1] ?? "0") + fraction.padEnd(places, "0")).replace(/^0+(?=\d)/, "");
    if (digits.length > String(maximum).length) throw invalid(field, message);
    const units = BigInt(digits);
    if (units > maximum) throw invalid(field, message);
    return units;
}

function quantity(input, mode, unit, field) {
    const label = LABELS[mode][field];
    if (mode === "requests") {
        return decimalUnits(input, 0, MAX_WHOLE, field,
            `${label} must be a whole number from 0 to 9,007,199,254,740,991.`);
    }

    if (!Number.isSafeInteger(unit) || unit <= 0) {
        throw invalid(field, `Select a valid unit for ${label.toLowerCase()}.`);
    }
    const value = decimalUnits(input, TIME_DECIMALS, MAX_SECONDS, field,
        `${label} must be nonnegative with up to ${TIME_DECIMALS} decimal places.`);
    const seconds = value * BigInt(unit);
    if (seconds > MAX_SECONDS) throw invalid(field, `${label} is too large. Use a shorter duration.`);
    return seconds;
}

/** Calculate with scaled integers. Output amounts are whole requests or seconds. */
export function calculateSlo({ mode, target, total, used, observed, totalUnit = 1, usedUnit = 1, observedUnit = 1 }) {
    if (mode !== "time" && mode !== "requests") throw invalid("mode", "Choose time or requests.");
    const targetUnits = decimalUnits(target, TARGET_DECIMALS, TARGET_SCALE, "target",
        `SLO target must be a percentage from 0 to 100 with up to ${TARGET_DECIMALS} decimal places.`);
    const totalUnits = quantity(total, mode, totalUnit, "total");
    const usedUnits = quantity(used, mode, usedUnit, "used");
    const observedUnits = observed == null || (typeof observed === "string" && !observed.trim())
        ? totalUnits
        : quantity(observed, mode, observedUnit, "observed");

    if (observedUnits > totalUnits) {
        throw invalid("observed", `${LABELS[mode].observed} cannot exceed ${LABELS[mode].total.toLowerCase()}.`);
    }
    if (usedUnits > observedUnits) {
        throw invalid("used", `${LABELS[mode].used} cannot exceed ${LABELS[mode].observed.toLowerCase()}.`);
    }

    const failureFraction = TARGET_SCALE - targetUnits;
    // Request budgets are rounded down. Burn rate still uses the unrounded fraction.
    const requestMode = mode === "requests";
    const allowed = requestMode ? totalUnits * failureFraction / TARGET_SCALE : totalUnits * failureFraction;
    const consumed = requestMode ? usedUnits : usedUnits * TARGET_SCALE;
    const difference = allowed - consumed;
    const toAmount = requestMode ? Number : amount => Number(`${amount}e-${TIME_DECIMALS + FRACTION_DECIMALS}`);

    let burnRate = null;
    if (observedUnits !== 0n && failureFraction !== 0n) {
        burnRate = Number(usedUnits * TARGET_SCALE) / Number(observedUnits * failureFraction);
    } else if (usedUnits !== 0n) {
        burnRate = Infinity;
    }

    return {
        allowed: toAmount(allowed),
        used: toAmount(consumed),
        remaining: difference > 0n ? toAmount(difference) : 0,
        over: difference < 0n ? toAmount(-difference) : 0,
        burnRate,
    };
}
