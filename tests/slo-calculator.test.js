import assert from "node:assert/strict";
import test from "node:test";
import { calculateSlo } from "../tools/slo/calculator.js";

test("floors request budgets using the exact target percentage", () => {
    assert.deepEqual(calculateSlo({ mode: "requests", target: "99.9", total: "1000", used: "1" }), {
        allowed: 1, used: 1, remaining: 0, over: 0, burnRate: 1,
    });
    assert.equal(calculateSlo({ mode: "requests", target: "99.999999", total: "100000000", used: "0" }).allowed, 1);
    assert.equal(calculateSlo({ mode: "requests", target: "0", total: "9007199254740991", used: "0" }).allowed,
        Number.MAX_SAFE_INTEGER);
});

test("uses observed traffic and an unrounded budget to calculate burn", () => {
    assert.deepEqual(calculateSlo({ mode: "requests", target: "99", total: "1000", used: "1", observed: "50" }), {
        allowed: 10, used: 1, remaining: 9, over: 0, burnRate: 2,
    });
    assert.deepEqual(calculateSlo({ mode: "requests", target: "99.9", total: "500", used: "1" }), {
        allowed: 0, used: 1, remaining: 0, over: 1, burnRate: 2,
    });
});

test("converts fractional time inputs using their individual units", () => {
    assert.deepEqual(calculateSlo({
        mode: "time", target: "99", total: "1.5", totalUnit: 3600, used: ".5", usedUnit: 60,
        observed: ".5", observedUnit: 3600,
    }), { allowed: 54, used: 30, remaining: 24, over: 0, burnRate: 5 / 3 });
    assert.deepEqual(calculateSlo({
        mode: "time", target: "99.9", total: "30", totalUnit: 86400, used: "0", observed: "", observedUnit: 60,
    }), { allowed: 2592, used: 0, remaining: 2592, over: 0, burnRate: 0 });
});

test("preserves fractional time and separates consumption over budget", () => {
    assert.equal(calculateSlo({ mode: "time", target: "0", total: "32.123456789", used: "0" }).allowed, 32.123456789);
    assert.deepEqual(calculateSlo({ mode: "time", target: "99.9", total: "1", used: ".001000001" }), {
        allowed: 0.001, used: 0.001000001, remaining: 0, over: 0.000000001, burnRate: 1.000001,
    });
    assert.deepEqual(calculateSlo({ mode: "time", target: "99.9", total: "1", used: ".000999999" }), {
        allowed: 0.001, used: 0.000999999, remaining: 0.000000001, over: 0, burnRate: 0.999999,
    });
});

test("handles zero allowance and zero observation explicitly", () => {
    assert.equal(calculateSlo({ mode: "requests", target: "100", total: "10", used: "0" }).burnRate, null);
    assert.equal(calculateSlo({ mode: "requests", target: "100", total: "10", used: "1" }).burnRate, Infinity);
    assert.equal(calculateSlo({ mode: "time", target: "99", total: "10", used: "0", observed: "0" }).burnRate, null);
});

test("rejects invalid field values and inconsistent observation windows", () => {
    const input = { mode: "requests", target: "99", total: "1000", used: "0" };
    const cases = [
        [{ target: "101" }, "target"],
        [{ target: "99.9999999" }, "target"],
        [{ total: "9007199254740992" }, "total"],
        [{ used: "0.5" }, "used"],
        [{ observed: "1001" }, "observed"],
        [{ used: "2", observed: "1" }, "used"],
        [{ observed: "0", used: "1" }, "used"],
        [{ mode: "time", total: "1", totalUnit: 60, observed: "61" }, "observed"],
        [{ mode: "time", total: "1", totalUnit: 0 }, "total"],
    ];
    for (const [fields, field] of cases) {
        assert.throws(() => calculateSlo({ ...input, ...fields }), error => {
            return error instanceof RangeError && error.field === field;
        });
    }
});
