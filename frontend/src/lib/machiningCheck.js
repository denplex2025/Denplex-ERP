// Words and counts for the machining check on Machining Quote. The one rule that matters here:
// anything that was not judged reads as "not checked", never as a pass.

export const NOT_CHECKED = (reason) => ({ status: "not_checked", reason, findings: [], rules: [], complete: false });

const things = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** { tone, text }: the one line under the file box and at the top of the card. */
export function checkSummary(res) {
  if (!res) return null;
  const cannot = (res.findings || []).filter((f) => f.level === "cannot").length;
  const hard = (res.findings || []).length - cannot;
  const cost = hard ? `${things(hard, "thing costs", "things cost")} more` : "";
  if (cannot) {
    const bad = `Can't be milled as drawn: ${things(cannot, "problem", "problems")}`;
    return { tone: "bad", text: hard ? `${bad}, and ${cost}` : bad };
  }
  if (hard && res.complete) return { tone: "warn", text: `Can be milled, but ${cost}` };
  if (hard) return { tone: "warn", text: `${cost[0].toUpperCase()}${cost.slice(1)}, and part of the check didn't finish` };
  if (res.status === "clear" && res.complete) return { tone: "good", text: "No machining problems found" };
  return { tone: "none", text: res.reason ? `Not checked. ${res.reason}` : "Not fully checked, so don't take it as clear" };
}

/** The rules that found nothing, and the ones that were not judged, as short lists of names. */
export function checkedRules(res) {
  const rules = res?.rules || [];
  const name = (r) => r.title.toLowerCase();
  const missed = {};
  rules.filter((r) => r.status === "not_checked").forEach((r) => {
    (missed[r.note || ""] = missed[r.note || ""] || []).push(name(r));
  });
  return {
    fine: rules.filter((r) => r.status === "passed").map(name),
    missed: Object.entries(missed).map(([note, names]) => ({ note, names })),
  };
}

/** A typed cutter size as the check accepts it, or null for "use the default". */
export function cutterSize(v) {
  const n = Number(v);
  return v !== "" && Number.isFinite(n) && n >= 0.2 && n <= 50 ? n : null;
}

export const listed = (a, word = "and") => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} ${word} ${a[a.length - 1]}`);
