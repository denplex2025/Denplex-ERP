import api from "@/lib/api";

/** Download a document's PDF. copy: "original" (default), "duplicate", "triplicate", or "all" for
 *  the three marked copies GST asks for when goods move. */
export async function downloadCopies(endpoint, row, copy = "all") {
  const r = await api.get(`${endpoint}/${row.id}/pdf`, { params: { copy }, responseType: "blob" });
  const url = URL.createObjectURL(r.data);
  const a = document.createElement("a");
  a.href = url; a.download = `${row.code || "document"}${copy === "all" ? " - 3 copies" : ""}.pdf`; a.click();
  URL.revokeObjectURL(url);
}
