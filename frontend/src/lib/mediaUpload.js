import { useSyncExternalStore } from "react";
import api from "@/lib/api";

// Uploads for social posts from a phone.
//
// The file goes up in small parts (see backend/social_media_files.py). A part that fails is sent
// again on its own, and nothing is lost while the phone is offline: the upload waits and carries on
// when the connection is back. Uploads live here and not in a page, so you can move around the app
// while one runs. Closing the app ends it.

const TOGETHER = 3;              // parts on their way at the same time
const TRIES = 8;                 // for one part, not counting time spent offline
const PHOTO_SIDE = 2160;         // Instagram shows at most 1440 across; the rest is only slower to send

const jobs = new Map();          // id -> { id, postId, name, isVideo, preview, size, sent, state, error }
const lines = new Map();         // postId -> promise, so a post's files go up one after another
const watchers = new Set();
let snapshot = [];

function changed() {
  snapshot = [...jobs.values()];
  watchers.forEach((f) => f());
}
function set(id, patch) {
  if (!jobs.has(id)) return;
  jobs.set(id, { ...jobs.get(id), ...patch });
  changed();
}

const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
const offline = () => typeof navigator !== "undefined" && navigator.onLine === false;
const backOnline = () => new Promise((r) => {
  const t = setInterval(() => { if (!offline()) { clearInterval(t); r(); } }, 1000);
});
const detail = (e, other) => e?.response?.data?.detail || other;
class Stopped extends Error {}

export const isVideo = (f) => (f.type || "").startsWith("video/") || /\.(mp4|m4v|mov|3gp|webm|mkv)$/i.test(f.name || "");
export const isMedia = (f) => isVideo(f) || (f.type || "").startsWith("image/") || /\.(jpe?g|png|heic|heif|webp)$/i.test(f.name || "");

export function size(bytes) {
  const mb = (bytes || 0) / 1048576;
  return mb < 0.1 ? "under 0.1 MB" : `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

/** One post is one video, or up to 10 photos. Says what was left out, so nothing vanishes quietly. */
export function pickable(files, { hasVideo = false, photos = 0 } = {}) {
  const ok = files.filter(isMedia);
  const videos = ok.filter(isVideo);
  const pics = ok.filter((f) => !isVideo(f));
  if (hasVideo) return { take: [], note: ok.length ? "This post already has a video. Remove it first, or start another post." : "" };
  if (videos.length && photos) return { take: [], note: "This post has photos. Put the video in its own post." };
  if (videos.length) return { take: videos.slice(0, 1), note: ok.length > 1 ? "A post holds one video, so only the first one was added." : "" };
  const room = Math.max(0, 10 - photos);
  return {
    take: pics.slice(0, room),
    note: pics.length > room ? "A post holds at most 10 photos." : files.length && !ok.length ? "Pick a video or a photo." : "",
  };
}

/** A photo made smaller on the phone before it is sent. The original when that can't be done (HEIC on Android). */
export async function shrinkPhoto(file) {
  try {
    if (typeof createImageBitmap !== "function") return file;
    const img = await createImageBitmap(file, { imageOrientation: "from-image" });
    const k = Math.min(1, PHOTO_SIDE / Math.max(img.width, img.height));
    if (k === 1 && file.type === "image/jpeg" && file.size < 1.5 * 1048576) return file;
    const c = document.createElement("canvas");
    c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
    const x = c.getContext("2d");
    x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height);
    x.drawImage(img, 0, 0, c.width, c.height);
    const blob = await new Promise((r) => { c.toBlob(r, "image/jpeg", 0.9); });
    if (!blob || (blob.size >= file.size && file.type === "image/jpeg")) return file;
    return new File([blob], `${(file.name || "photo").replace(/\.[^.]+$/, "")}.jpg`, { type: "image/jpeg" });
  } catch { return file; }
}

async function withRetry(id, call) {
  for (let i = 0; ; i += 1) {
    if (!jobs.has(id)) throw new Stopped();
    if (offline()) { set(id, { state: "offline" }); await backOnline(); set(id, { state: "sending" }); }
    try { return await call(); } catch (e) {
      if (!jobs.has(id)) throw new Stopped();
      const code = e?.response?.status;
      if (code && code < 500 && code !== 408 && code !== 429) throw e;     // the server said no: asking again won't help
      if (offline()) { i -= 1; continue; }
      if (i + 1 >= TRIES) throw e;
      await wait(Math.min(15000, 700 * 2 ** i));
    }
  }
}

async function run(id, original) {
  const { postId } = jobs.get(id);
  let up = null;
  try {
    set(id, { state: "sending" });
    const file = isVideo(original) ? original : await shrinkPhoto(original);
    set(id, { size: file.size });
    const quiet = { silent: true };
    up = (await withRetry(id, () => api.post(`/marketing/posts/${postId}/uploads`, { name: file.name || "file", mime: file.type || "", size: file.size }, quiet))).data;

    const done = new Array(up.parts).fill(0);
    const tell = () => set(id, { sent: Math.min(file.size, done.reduce((a, b) => a + b, 0)) });
    const send = async (i) => {
      const blob = file.slice(i * up.part_size, (i + 1) * up.part_size);
      await withRetry(id, () => api.put(`/marketing/uploads/${up.id}/${i}`, blob, {
        ...quiet, timeout: 120000, headers: { "Content-Type": "application/octet-stream" },
        onUploadProgress: (ev) => { done[i] = Math.min(blob.size, ev.loaded || 0); tell(); },
      }));
      done[i] = blob.size; tell();
    };
    let todo = Array.from({ length: up.parts }, (_, i) => i);
    let r = null;
    while (todo.length) {
      const line = [...todo];
      let failed = null;
      await Promise.all(Array.from({ length: TOGETHER }, async () => {
        while (line.length && !failed) {
          try { await send(line.shift()); } catch (e) { failed = failed || e; }
        }
      }));
      if (failed) throw failed;
      set(id, { state: "preparing" });
      r = (await withRetry(id, () => api.post(`/marketing/uploads/${up.id}/finish`, null, quiet))).data;
      todo = r.missing || [];
    }
    while (r.state === "preparing") {
      await wait(1500);
      r = (await withRetry(id, () => api.get(`/marketing/uploads/${up.id}`, quiet))).data;
    }
    if (r.state !== "done") { set(id, { state: "failed", error: r.error || "The file couldn't be prepared." }); return; }
    set(id, { state: "done", post: r.post, sent: file.size });
  } catch (e) {
    if (e instanceof Stopped) {
      if (up) api.delete(`/marketing/uploads/${up.id}`, { silent: true }).catch(() => {});
      return;
    }
    set(id, { state: "failed", error: detail(e, "The connection kept dropping. Try again when it's better.") });
  }
}

let next = 1;
const files = new Map();
let awake = null;

async function keepScreenOn() {      // a phone that sleeps stops the upload
  const busy = busyUploads().length > 0;
  try {
    if (busy && !awake && navigator.wakeLock && document.visibilityState === "visible") {
      awake = await navigator.wakeLock.request("screen");
      awake.addEventListener("release", () => { awake = null; });
    } else if (!busy && awake) { await awake.release(); awake = null; }
  } catch { awake = null; }
}
const beforeClosing = (e) => { if (busyUploads().length) { e.preventDefault(); e.returnValue = ""; } };
if (typeof window !== "undefined") {
  window.addEventListener("beforeunload", beforeClosing);
  document.addEventListener("visibilitychange", keepScreenOn);
  // Say so at once, not when the parts already on their way give up.
  const swap = (from, to) => jobs.forEach((j) => { if (j.state === from) set(j.id, { state: to }); });
  window.addEventListener("offline", () => swap("sending", "offline"));
  window.addEventListener("online", () => swap("offline", "sending"));
}

function queue(id) {
  const { postId } = jobs.get(id);
  const go = (lines.get(postId) || Promise.resolve()).then(() => (jobs.has(id) ? run(id, files.get(id)) : null)).finally(keepScreenOn);
  lines.set(postId, go);
  keepScreenOn();
  return go;
}

export function addUploads(postId, list) {
  return list.map((f) => {
    const id = `u${next}`; next += 1;
    files.set(id, f);
    jobs.set(id, { id, postId, name: f.name, isVideo: isVideo(f), preview: URL.createObjectURL(f), size: f.size, sent: 0, state: "waiting", error: "" });
    changed();
    queue(id);
    return id;
  });
}
export function retryUpload(id) { if (jobs.get(id)?.state === "failed") { set(id, { state: "waiting", error: "", sent: 0 }); queue(id); } }
export function removeUpload(id) {
  const j = jobs.get(id);
  if (!j) return;
  jobs.delete(id); files.delete(id);
  URL.revokeObjectURL(j.preview);
  changed(); keepScreenOn();
}
export const busyUploads = () => [...jobs.values()].filter((j) => !["done", "failed"].includes(j.state));

export function useUploads(postId) {
  const all = useSyncExternalStore((f) => { watchers.add(f); return () => watchers.delete(f); }, () => snapshot);
  return postId ? all.filter((j) => j.postId === postId) : all;
}

/** "42% of 130 MB" and the other lines a person reads under the bar. */
export function uploadLabel(j) {
  if (j.state === "waiting") return "Waiting for its turn";
  if (j.state === "offline") return "No connection. It carries on by itself when you're back online.";
  if (j.state === "preparing") return j.isVideo ? "Sent. Getting the video ready to post, this can take a minute or two." : "Sent. Getting the photo ready.";
  if (j.state === "failed") return j.error;
  if (j.state === "done") return "Ready";
  return `${Math.min(99, Math.floor((j.sent / (j.size || 1)) * 100))}% of ${size(j.size)}`;
}
