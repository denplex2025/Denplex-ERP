import { FileText, ExternalLink } from "lucide-react";

// Inline PDF preview that also works in Koshix portrait.
//
// Desktop browsers draw a PDF inside an <iframe>; phone browsers don't (Android starts a download,
// iOS shows the first page only, unscrollable). Below 640px this shows a card that opens the PDF
// in the phone's own viewer instead, so every "Preview" tab is usable on a phone.
export const wideScreen = () =>
  typeof window === "undefined" || window.matchMedia("(min-width: 640px)").matches;

export default function PdfFrame({ src, title = "PDF preview", label, className = "w-full h-full border-0", testid }) {
  if (!src) return null;
  if (wideScreen()) return <iframe title={title} src={src} className={className} data-testid={testid} />;
  return (
    <div className="h-full min-h-[220px] flex flex-col items-center justify-center gap-3 p-6 text-center bg-slate-50" data-testid={testid}>
      <div className="h-12 w-12 rounded-full bg-white border border-slate-200 flex items-center justify-center">
        <FileText className="h-5 w-5 text-slate-500" />
      </div>
      <div className="text-sm text-slate-600">Phones open PDFs in their own viewer.</div>
      <a
        href={src}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1.5 h-11 px-5 rounded-md bg-red-600 hover:bg-red-700 text-white text-sm font-medium"
      >
        <ExternalLink className="h-4 w-4" /> Open {label || "PDF"}
      </a>
    </div>
  );
}
