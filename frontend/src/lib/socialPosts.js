import {
  Facebook, Instagram, Linkedin, Youtube, MapPin, Film, Image as ImageIcon, Images,
  CheckCircle2, Clock, AlertTriangle, CircleDashed, Loader2, X,
} from "lucide-react";

// What the laptop page (Marketing, Posts) and the phone app share about social posts.

export const PLATFORM = {
  instagram: { label: "Instagram", icon: Instagram, color: "#C13584" },
  facebook: { label: "Facebook", icon: Facebook, color: "#1877F2" },
  linkedin: { label: "LinkedIn", icon: Linkedin, color: "#0A66C2" },
  youtube: { label: "YouTube", icon: Youtube, color: "#FF0000" },
  google_business: { label: "Google Business", icon: MapPin, color: "#34A853" },
};
export const ORDER = ["instagram", "facebook", "linkedin", "youtube", "google_business"];
export const TOPIC_LABEL = { fixtures: "Jigs and fixtures", machining: "Machining", industries: "Industries served" };
export const KIND = { video: { label: "Video", icon: Film }, image: { label: "Photo", icon: ImageIcon }, carousel: { label: "Carousel", icon: Images } };

export const STATUS = {
  draft: { label: "Draft", cls: "text-slate-500", icon: CircleDashed },
  scheduled: { label: "Scheduled", cls: "text-sky-700", icon: Clock },
  publishing: { label: "Posting", cls: "text-amber-700", icon: Loader2 },
  processing: { label: "Processing", cls: "text-amber-700", icon: Loader2 },
  published: { label: "Posted", cls: "text-emerald-700", icon: CheckCircle2 },
  partly_published: { label: "Partly posted", cls: "text-amber-700", icon: AlertTriangle },
  failed: { label: "Failed", cls: "text-red-700", icon: AlertTriangle },
  cancelled: { label: "Cancelled", cls: "text-slate-500", icon: X },
};

export const n = (v) => (v === null || v === undefined ? "—" : new Intl.NumberFormat("en-IN").format(Math.round(v)));
export const when = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "");

export function supports(platform, kind) {
  if (platform === "youtube") return kind === "video";
  if (platform === "google_business") return kind === "image" || kind === "carousel";
  return true;
}

export const LIMITS = { instagram: 2200, facebook: 5000, linkedin: 3000, google_business: 1500, youtube_title: 100, youtube_description: 5000 };
