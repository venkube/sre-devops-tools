import { calculateSlo } from "./calculator.js";

const byId = id => document.getElementById(id);
const form = byId("slo-form");
const error = byId("slo-error");
const windowField = byId("slo-window");
const result = byId("slo-result");
const empty = byId("slo-result-empty");
const announcement = byId("slo-announcement");
const targetField = byId("slo-target");
const numberFormat = new Intl.NumberFormat("en", { maximumFractionDigits: 6 });

function formatDuration(seconds) {
    if (seconds > 0 && seconds < 0.001) {
        const milliseconds = seconds * 1000;
        return milliseconds < 0.001 ? "<0.001 ms" : `${numberFormat.format(milliseconds)} ms`;
    }

    const rounded = Number(seconds.toFixed(6));
    if (rounded < 60) return `${numberFormat.format(rounded)} ${rounded === 1 ? "second" : "seconds"}`;

    const parts = [];
    let remainder = rounded;
    for (const [unit, size] of [["d", 86400], ["h", 3600], ["min", 60]]) {
        const count = Math.floor(remainder / size);
        if (count) parts.push(`${numberFormat.format(count)} ${unit}`);
        remainder -= count * size;
    }
    if (remainder) parts.push(`${numberFormat.format(remainder)} sec`);
    return parts.join(" ");
}

function formatRequests(count) {
    return `${numberFormat.format(count)} ${count === 1 ? "request" : "requests"}`;
}

function formatBurn(rate) {
    if (rate === null) return "—";
    if (rate === Infinity) return "∞×";
    return rate > 0 && rate < 0.000001 ? "<0.000001×" : `${numberFormat.format(rate)}×`;
}

function readInputs() {
    const mode = form.elements.mode.value;
    const time = mode === "time";
    const custom = time && windowField.value === "custom";
    const fields = {
        target: targetField,
        total: byId(time ? "slo-custom" : "slo-eligible"),
        used: byId(time ? "slo-downtime" : "slo-failed"),
        observed: byId(time ? "slo-elapsed" : "slo-observed"),
    };

    byId("slo-time-fields").hidden = !time;
    byId("slo-request-fields").hidden = time;
    byId("slo-custom-fields").hidden = !custom;
    if (time && !custom) fields.total = windowField;

    return {
        fields,
        options: {
            mode,
            target: fields.target.value,
            total: fields.total.value,
            used: fields.used.value,
            observed: fields.observed.value,
            totalUnit: custom ? Number(byId("slo-custom-unit").value) : 1,
            usedUnit: time ? Number(byId("slo-downtime-unit").value) : 1,
            observedUnit: time ? Number(byId("slo-elapsed-unit").value) : 1,
        },
    };
}

function render(announce = false) {
    error.textContent = "";
    announcement.textContent = "";
    for (const field of form.querySelectorAll("[aria-invalid]")) {
        field.removeAttribute("aria-invalid");
        field.removeAttribute("aria-errormessage");
    }

    const { fields, options } = readInputs();
    let values;
    try {
        const badInput = Object.keys(fields).find(name => fields[name].validity.badInput);
        if (badInput) {
            const invalid = new RangeError("Enter a valid number.");
            invalid.field = badInput;
            throw invalid;
        }
        values = calculateSlo(options);
    } catch (failure) {
        if (!(failure instanceof RangeError)) throw failure;
        const field = fields[failure.field];
        if (field) {
            field.setAttribute("aria-invalid", "true");
            field.setAttribute("aria-errormessage", "slo-error");
            if (announce) {
                const observation = field.closest("details");
                if (observation) observation.open = true;
                field.focus();
            }
        }
        error.textContent = failure.message;
        result.hidden = true;
        empty.hidden = false;
        return;
    }

    const time = options.mode === "time";
    const formatAmount = time ? formatDuration : formatRequests;
    const total = formatAmount(Number(options.total) * options.totalUnit);
    const target = numberFormat.format(Number(options.target));
    byId("slo-result-scope").textContent = time ? `${target}% target over ${total}` : `${target}% target across ${total}`;
    byId("slo-allowed-label").textContent = time ? "Allowed downtime" : "Allowed failed requests";
    for (const key of ["allowed", "used", "remaining"]) {
        byId(`slo-${key}`).textContent = formatAmount(values[key]);
    }

    const over = byId("slo-over");
    over.hidden = values.over === 0;
    over.textContent = values.over ? `Budget exceeded by ${formatAmount(values.over)}.` : "";
    byId("slo-burn-rate").textContent = formatBurn(values.burnRate);

    const note = byId("slo-burn-note");
    if (Number(options.target) === 100) {
        note.textContent = "A 100% target allows zero failures.";
    } else if (values.burnRate === null) {
        note.textContent = "Burn rate requires a nonzero observation.";
    } else if (options.observed === "") {
        note.textContent = time ? "Burn rate uses the full measurement window." : "Burn rate uses the eligible request total.";
    } else {
        const observation = formatAmount(Number(options.observed) * options.observedUnit);
        note.textContent = `Burn rate measured over ${observation}.`;
    }

    result.hidden = false;
    empty.hidden = true;
    if (announce) {
        byId("slo-result-title").focus();
        announcement.textContent = `Allowed ${formatAmount(values.allowed)}. ${formatAmount(values.remaining)} remaining. ${over.textContent}`.trim();
    }
}

try {
    if (localStorage.getItem("eks-compatibility-theme") === "dark") {
        document.documentElement.dataset.theme = "dark";
    }
} catch {
    // Storage may be unavailable in a private browsing context.
}

form.addEventListener("submit", event => {
    event.preventDefault();
    render(true);
});
form.addEventListener("input", () => render());
render();
