import { useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { inr } from "@/components/erp/Primitives";
import { Paperclip, Send } from "lucide-react";
import { toast } from "sonner";

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const toHtml = (text) => text.trim().split(/\n{2,}/).map((p) => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");
const addresses = (s) => s.split(/[,;\s]+/).filter(Boolean);

const readBase64 = (blob) => new Promise((res, rej) => {
  const r = new FileReader();
  r.onload = () => res(String(r.result).split(",")[1]); r.onerror = rej; r.readAsDataURL(blob);
});

/**
 * One email window for every document: shows who it goes to, the subject, the words and the file,
 * and nothing leaves until Send is pressed. The Email buttons used to send on the first click.
 *
 *   const { emailDoc, compose, emailDialog } = useEmailDialog();
 *   emailDoc({ party, partyLabel: "Customer", partyName, docLabel: "Quotation", row, pdf: `/quotations/${row.id}/pdf`, companyName });
 *   compose({ to, subject, text, onSent });     // no file
 *   ... {emailDialog}
 */
export function useEmailDialog() {
  const [mail, setMail] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setMail((m) => ({ ...m, [k]: v }));

  const emailDoc = ({ party, partyLabel, partyName, docLabel, row, pdf, companyName }) => {
    if (!party) { toast.error(`"${partyName || "This party"}" isn't in the ${partyLabel} list yet. Add them first.`); return; }
    setMail({
      to: party.email || "", subject: `${docLabel} ${row.code}`, pdf, filename: `${row.code}.pdf`,
      text: `Hi ${party.name},\n\nPlease find ${docLabel} ${row.code} attached. Total: ${inr(row.total)}.\n\n${companyName || "Denplex Engineering Company"}`,
    });
  };

  const send = async () => {
    const to = addresses(mail.to);
    if (!to.length || to.some((a) => !/^[^@]+@[^@]+\.[^@]+$/.test(a))) { toast.error("Enter a valid email address"); return; }
    setBusy(true);
    try {
      const file = mail.pdf ? { attachment_base64: await readBase64((await api.get(mail.pdf, { responseType: "blob" })).data), attachment_filename: mail.filename } : {};
      const r = await api.post("/email/send", { to, subject: mail.subject, html: toHtml(mail.text), ...file });
      toast.success(`Sent to ${to.join(", ")} from ${r.data?.from || "your mailbox"}`);
      mail.onSent?.();
      setMail(null);
    } catch (e) {
      const d = e?.response?.data?.detail;
      toast.error(typeof d === "string" ? d : "Email not sent. Check Settings, Email Accounts.");
    } finally { setBusy(false); }
  };

  const emailDialog = (
    <Dialog open={!!mail} onOpenChange={(v) => { if (!v && !busy) setMail(null); }}>
      <DialogContent className="rounded-sm max-w-xl" data-testid="email-dialog">
        <DialogHeader><DialogTitle className="font-display">Send email</DialogTitle></DialogHeader>
        {mail && (
          <div className="space-y-3">
            <Row label="To"><Input value={mail.to} onChange={(e) => set("to", e.target.value)} placeholder="name@company.com" className="rounded-sm" data-testid="email-to" /></Row>
            <Row label="Subject"><Input value={mail.subject} onChange={(e) => set("subject", e.target.value)} className="rounded-sm" data-testid="email-subject" /></Row>
            <Row label="Message"><Textarea value={mail.text} onChange={(e) => set("text", e.target.value)} rows={9} className="rounded-sm" data-testid="email-text" /></Row>
            {mail.pdf && <p className="flex items-center gap-1.5 text-sm text-slate-600"><Paperclip className="h-4 w-4" /> {mail.filename}</p>}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" className="rounded-sm" onClick={() => setMail(null)} disabled={busy}>Cancel</Button>
          <Button onClick={send} disabled={busy} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="email-send"><Send className="h-4 w-4" /> {busy ? "Sending…" : "Send"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
  return { emailDoc, compose: setMail, emailDialog };
}

const Row = ({ label, children }) => <div><Label className="text-[13px] font-medium text-slate-700">{label}</Label><div className="mt-1">{children}</div></div>;
