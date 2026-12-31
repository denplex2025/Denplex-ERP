import { checkSummary, checkedRules, cutterSize, listed, NOT_CHECKED } from "./machiningCheck";

const f = (level) => ({ level });

test("says what can't be made and what costs more", () => {
  expect(checkSummary({ status: "cannot", complete: true, findings: [f("cannot"), f("hard"), f("hard")] }))
    .toEqual({ tone: "bad", text: "Can't be milled as drawn: 1 problem, and 2 things cost more" });
  expect(checkSummary({ status: "cannot", complete: false, findings: [f("cannot"), f("cannot")] }).text).toBe("Can't be milled as drawn: 2 problems");
  expect(checkSummary({ status: "hard", complete: true, findings: [f("hard")] })).toEqual({ tone: "warn", text: "Can be milled, but 1 thing costs more" });
});

test("only a finished, empty check reads as clear", () => {
  expect(checkSummary({ status: "clear", complete: true, findings: [] }).tone).toBe("good");
  for (const r of [NOT_CHECKED("It broke."), { status: "clear", complete: false, findings: [] }, { status: "not_checked", findings: [] }, {}]) {
    expect(checkSummary(r).tone).toBe("none");
    expect(checkSummary(r).text).toMatch(/^Not /);
  }
  const part = checkSummary({ status: "hard", complete: false, findings: [f("hard")] });
  expect(part.text).toBe("1 thing costs more, and part of the check didn't finish");
  expect(checkSummary(null)).toBe(null);
});

test("rules not judged are kept apart from rules that passed", () => {
  const r = checkedRules({ rules: [
    { title: "Deep holes", status: "passed" }, { title: "Thin walls", status: "not_checked", note: "ran out of time" },
    { title: "Undercuts", status: "not_checked", note: "ran out of time" }, { title: "Small corner radii", status: "found" }] });
  expect(r).toEqual({ fine: ["deep holes"], missed: [{ note: "ran out of time", names: ["thin walls", "undercuts"] }] });
});

test("cutter size", () => {
  expect([cutterSize("4"), cutterSize(""), cutterSize("0"), cutterSize("abc"), cutterSize("80")]).toEqual([4, null, null, null, null]);
  expect([listed([]), listed(["a"]), listed(["a", "b", "c"]), listed(["a", "b"], "or")]).toEqual(["", "a", "a, b and c", "a or b"]);
});
