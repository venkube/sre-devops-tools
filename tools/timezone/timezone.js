const byId = (id) => document.getElementById(id);
const form = byId("timezone-form");
const dateInput = byId("utc-date");
const timeInput = byId("utc-time");
const zoneInput = byId("timezone-name");
const error = byId("timezone-error");
const result = byId("timezone-result");
const empty = byId("timezone-empty");
const status = byId("timezone-status");
const copyFallback = byId("timezone-copy-fallback");
const manualCopy = byId("timezone-copy-text");
const fields = [dateInput, timeInput, zoneInput];

const commonZones = [
    "UTC", "America/Los_Angeles", "America/New_York", "America/Sao_Paulo",
    "Asia/Dubai", "Asia/Kathmandu", "Asia/Kolkata", "Asia/Singapore", "Asia/Tokyo",
    "Australia/Adelaide", "Australia/Sydney", "Europe/Berlin", "Europe/Kyiv",
    "Europe/London", "Pacific/Auckland",
];

const utcDatePattern = /^(?!0000)\d{4}-\d{2}-\d{2}$/;
const utcTimePattern = /^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?$/;
const zonePattern = /^[A-Za-z][A-Za-z0-9._+-]*(?:\/[A-Za-z0-9._+-]+)*$/;
const locale = "en-GB-u-ca-gregory";
let copyText = "";

function populateTimezones() {
    const browserZones = Intl.supportedValuesOf?.("timeZone") ?? [];
    const allZones = [...new Set([...commonZones, ...browserZones])].sort();
    const options = allZones.map((zone) => {
        const option = document.createElement("option");
        option.value = zone;
        option.label = zone.split("/").reverse().join(", ").replaceAll("_", " ");
        return option;
    });
    byId("timezone-options").replaceChildren(...options);
}

function setCurrentUtc() {
    const now = new Date().toISOString();
    dateInput.value = now.slice(0, 10);
    timeInput.value = now.slice(11, 19);
}

function clearError() {
    error.textContent = "";
    for (const field of fields) {
        field.removeAttribute("aria-invalid");
        field.removeAttribute("aria-errormessage");
    }
}

function fail(field, message, focus) {
    error.textContent = message;
    field.setAttribute("aria-invalid", "true");
    field.setAttribute("aria-errormessage", "timezone-error");
    result.hidden = true;
    empty.hidden = false;
    copyText = "";
    if (focus) field.focus();
}

function partsFor(instant, timeZone, options) {
    const parts = new Intl.DateTimeFormat(locale, { timeZone, ...options }).formatToParts(instant);
    return Object.fromEntries(parts.map(({ type, value }) => [type, value]));
}

function readLocal(instant, timeZone) {
    const date = new Intl.DateTimeFormat(locale, { timeZone, dateStyle: "full" }).format(instant);
    const calendar = partsFor(instant, timeZone, {
        year: "numeric", month: "2-digit", day: "2-digit", era: "short",
    });
    const time = new Intl.DateTimeFormat(locale, {
        timeZone, hourCycle: "h23", hour: "2-digit", minute: "2-digit", second: "2-digit",
    }).format(instant);
    const { timeZoneName } = partsFor(instant, timeZone, { timeZoneName: "longOffset" });
    const offset = timeZoneName === "GMT" ? "UTC+00:00" : timeZoneName.replace(/^GMT/, "UTC");
    const isBeforeEra = calendar.era === "BC";
    const localYear = isBeforeEra ? 1 - Number(calendar.year) : Number(calendar.year);
    const localDay = localYear * 10000 + Number(calendar.month) * 100 + Number(calendar.day);
    const sourceDay = instant.getUTCFullYear() * 10000 + (instant.getUTCMonth() + 1) * 100 + instant.getUTCDate();
    let rollover = "";
    if (localDay > sourceDay) rollover = "Next calendar day";
    if (localDay < sourceDay) rollover = "Previous calendar day";
    return { date: isBeforeEra ? `${date} BC` : date, time, offset, rollover };
}

function render(announce = false) {
    clearError();
    status.textContent = "";
    copyFallback.hidden = true;

    const date = dateInput.value;
    const time = timeInput.value;
    const zone = zoneInput.value.trim();
    if (!utcDatePattern.test(date)) return fail(dateInput, "Enter a valid UTC date.", announce);
    if (!utcTimePattern.test(time)) return fail(timeInput, "Enter a valid UTC time.", announce);

    const instant = new Date(`${date}T${time}Z`);
    if (Number.isNaN(instant.getTime()) || instant.toISOString().slice(0, 10) !== date) {
        return fail(dateInput, "Enter a valid UTC date.", announce);
    }
    if (!zonePattern.test(zone)) {
        return fail(zoneInput, "Enter a named timezone such as Asia/Kolkata or UTC.", announce);
    }

    let local;
    try {
        local = readLocal(instant, zone);
    } catch (exception) {
        if (!(exception instanceof RangeError)) throw exception;
        return fail(zoneInput, "Timezone not recognized. Choose an IANA timezone such as Asia/Kolkata.", announce);
    }

    const localTime = byId("local-time");
    localTime.textContent = local.time;
    localTime.dateTime = instant.toISOString();
    byId("local-date").textContent = local.date;
    byId("timezone-rollover").textContent = local.rollover;
    byId("result-timezone").textContent = zone;
    byId("utc-offset").textContent = local.offset;
    byId("source-time").textContent = `${date} ${instant.toISOString().slice(11, 19)} UTC`;
    copyText = `${local.date} ${local.time} ${local.offset} (${zone})`;
    result.hidden = false;
    empty.hidden = true;
    if (announce) status.textContent = `Converted to ${zone}.`;
}

form.addEventListener("submit", (event) => {
    event.preventDefault();
    render(true);
});
form.addEventListener("input", clearError);
byId("use-current-time").addEventListener("click", () => {
    setCurrentUtc();
    render(true);
});
byId("copy-timezone-result").addEventListener("click", async () => {
    const current = copyText;
    if (!current) return;
    try {
        await navigator.clipboard.writeText(current);
        if (copyText !== current) return;
        copyFallback.hidden = true;
        status.textContent = "Result copied.";
    } catch {
        if (copyText !== current) return;
        status.textContent = "Clipboard unavailable.";
        manualCopy.value = current;
        copyFallback.hidden = false;
        manualCopy.focus();
        manualCopy.select();
    }
});

try {
    if (localStorage.getItem("eks-compatibility-theme") === "dark") {
        document.documentElement.dataset.theme = "dark";
    }
} catch {
    // A blocked storage API does not affect time conversion.
}

populateTimezones();
setCurrentUtc();
zoneInput.value = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
render();
