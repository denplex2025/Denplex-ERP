import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { CircleCheck, CircleHelp, CircleX, Loader2, TriangleAlert } from "lucide-react";
import { checkSummary, checkedRules, cutterSize, listed } from "@/lib/machiningCheck";

const TONES = {
  bad: { Icon: CircleX, text: "text-red-700", box: "bg-red-50 border-red-200" },
  warn: { Icon: TriangleAlert, text: "text-amber-800", box: "bg-amber-50 border-amber-200" },
  good: { Icon: CircleCheck, text: "text-emerald-700", box: "bg-emerald-50 border-emerald-200" },
  none: { Icon: CircleHelp, text: "text-slate-600", box: "bg-slate-50 border-slate-200" },
};

/** One line under the file box, so the answer is seen before the rest of the form is filled in. */
export function MachiningCheckLine({ busy, result, onShow }) {
  if (busy) {
    return (
      <p className="mt-2 flex items-center gap-1.5 text-xs text-slate-500" role="status" data-testid="mq-check-line">
        <Loader2 className="h-3.5 w-3.5 animate-spin" /> Checking if this part can be machined
      </p>
    );
  }
  const s = checkSummary(result);
  if (!s) return null;
  const { Icon, text, box } = TONES[s.tone];
  return (
    <div className={`mt-2 flex items-start gap-2 rounded-md border px-3 py-2 text-xs ${box} ${text}`} role="status" data-testid="mq-check-line">
      <Icon className="mt-px h-3.5 w-3.5 shrink-0" />
      <span className="flex-1 font-medium">{s.text}</span>
      {result.findings?.length > 0 && (
        <button type="button" onClick={onShow} className="-my-2 shrink-0 py-2 font-semibold underline underline-offset-2">Show</button>
      )}
    </div>
  );
}

function Finding({ f }) {
  const bad = f.level === "cannot";
  return (
    <li className="flex gap-3 border-t border-slate-200 py-3 first:border-t-0">
      <span className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white ${bad ? "bg-red-700" : "bg-amber-700"}`}>
        {f.n}
      </span>
      <div className="min-w-0 text-sm">
        <div className="font-semibold text-slate-900">
          {f.title}
          <span className="font-normal text-slate-500">{f.count > 1 ? ` in ${f.count} places` : ""}</span>
        </div>
        <p className="text-slate-700">{f.what}</p>
        <p className="mt-0.5 text-slate-500">{f.fix}</p>
      </div>
    </li>
  );
}

/** The full result, beside the quote. Nothing here changes the price. */
export default function MachiningCheck({ busy, result, minTool, onMinTool }) {
  const s = checkSummary(result);
  if (!busy && !s) return null;
  const tone = s ? TONES[s.tone] : null;
  const findings = result?.findings || [];
  const groups = [["cannot", "Can't be milled as drawn"], ["hard", "Can be made, but costs more"]]
    .map(([level, title]) => ({ title, rows: findings.filter((f) => f.level === level) }))
    .filter((g) => g.rows.length);
  const { fine, missed } = checkedRules(result);
  const ran = (result?.rules || []).some((r) => r.status !== "not_checked");
  return (
    <Card data-testid="mq-check">
      <CardContent className="p-4">
        <div className="flex items-start justify-between gap-3">
          <h2 className="text-base font-bold">Machining check</h2>
          {busy && <span className="flex items-center gap-1.5 text-xs text-slate-500"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Checking</span>}
        </div>
        {s && (
          <div className={busy ? "opacity-50" : ""}>
            <p className={`mt-1 flex items-start gap-1.5 text-sm font-medium ${tone.text}`}>
              <tone.Icon className="mt-0.5 h-4 w-4 shrink-0" /> {s.text}
            </p>
            {(result.notes || []).map((n) => <p key={n} className="mt-1 text-sm text-amber-800">{n}</p>)}
            {(result.pictures || []).map((p, i) => (
              <img key={i} src={`data:image/png;base64,${p.png_base64}`} width={900} height={640}
                alt={`The part, with ${p.shows.length === 1 ? "problem" : "problems"} ${listed(p.shows.map(String))} marked`}
                className="mt-3 h-auto w-full rounded-md border border-slate-200 bg-white" />
            ))}
            {groups.map((g) => (
              <section key={g.title} className="mt-4">
                <h3 className="border-b border-slate-300 pb-1 text-xs font-semibold text-slate-600">{g.title}</h3>
                <ol>{g.rows.map((f) => <Finding key={f.n} f={f} />)}</ol>
              </section>
            ))}
            {ran && (
              <div className="mt-3 space-y-1.5 border-t border-slate-200 pt-3 text-xs text-slate-500">
                {missed.map((m) => (
                  <p key={m.note} className="font-medium text-amber-800">
                    Not checked: {listed(m.names)}{m.note ? ` (${m.note})` : ""}.
                  </p>
                ))}
                {fine.length > 0 && <p>Nothing found for {listed(fine)}.</p>}
                <p>
                  Uses common workshop limits, not your own. It doesn&apos;t look at {listed(result.not_covered || [], "or")},
                  and it doesn&apos;t change the price.
                </p>
              </div>
            )}
          </div>
        )}
        <label className="mt-3 flex items-center gap-2 text-xs text-slate-600">
          Smallest end mill you use
          <Input type="number" inputMode="decimal" min="0.2" max="50" step="0.5" value={minTool} placeholder="3"
            onChange={(e) => onMinTool(e.target.value)} className="h-9 w-20 text-right tabular-nums" data-testid="mq-min-tool" />
          mm
        </label>
        {minTool !== "" && cutterSize(minTool) === null && (
          <p className="mt-1 text-xs text-amber-800">Give a size between 0.2 and 50 mm. Until then the check uses 3 mm.</p>
        )}
      </CardContent>
    </Card>
  );
}
