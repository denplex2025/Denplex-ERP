import api from "@/lib/api";
import { addUploads, pickable, removeUpload, retryUpload, uploadLabel, useUploads } from "./mediaUpload";
import { renderHook } from "./testHook";

jest.mock("@/lib/api", () => ({ __esModule: true, default: { post: jest.fn(), put: jest.fn(), get: jest.fn(), delete: jest.fn(() => Promise.resolve()) } }));

const file = (name, type, n = 10) => new File([new Uint8Array(n)], name, { type });
const no = (status, detail) => Object.assign(new Error("x"), { response: status ? { status, data: { detail } } : undefined });
const until = async (get) => { for (let i = 0; i < 400; i += 1) { if (get()) return; await new Promise((r) => { setTimeout(r, 10); }); } throw new Error("never"); };

beforeEach(() => { URL.createObjectURL = () => "blob:x"; URL.revokeObjectURL = () => {}; Object.values(api).forEach((f) => f.mockReset()); api.delete.mockResolvedValue({}); });

test("one video, or up to ten photos", () => {
  const v = file("a.MOV", ""); const p = file("b.jpg", "image/jpeg");
  expect(pickable([p, v, p]).take).toEqual([v]);
  expect(pickable([p, v]).note).toMatch(/one video/);
  expect(pickable([v], { photos: 2 }).take).toEqual([]);
  expect(pickable([p], { hasVideo: true }).take).toEqual([]);
  expect(pickable(Array(4).fill(p), { photos: 8 }).take).toHaveLength(2);
  expect(pickable([file("a.pdf", "application/pdf")]).note).toBe("Pick a video or a photo.");
});

test("a dropped part and a part the server misses are sent again", async () => {
  api.post.mockImplementation((url) => {
    if (url.endsWith("/uploads")) return Promise.resolve({ data: { id: "s1", part_size: 4, parts: 3 } });
    const first = api.post.mock.calls.filter((c) => c[0].endsWith("/finish")).length === 1;
    return Promise.resolve({ data: first ? { state: "receiving", missing: [2] } : { state: "done", post: { id: "p1" } } });
  });
  let dropped = false;
  api.put.mockImplementation((url) => { if (url.endsWith("/1") && !dropped) { dropped = true; return Promise.reject(no()); } return Promise.resolve({}); });
  const h = renderHook(() => useUploads("p1"));
  const [id] = addUploads("p1", [file("a.mp4", "video/mp4")]);
  await until(() => h.now()[0]?.state === "done");
  const sent = api.put.mock.calls.map((c) => c[0].slice(-1)).sort();
  expect(sent).toEqual(["0", "1", "1", "2", "2"]);
  expect(api.put.mock.calls.find((c) => c[0].endsWith("/2"))[1].size).toBe(2);
  expect(h.now()[0].post.id).toBe("p1");
  removeUpload(id);
  await until(() => h.now().length === 0);
});

test("what the server refuses is shown once and can be tried again", async () => {
  api.post.mockRejectedValueOnce(no(400, "That file is 900 MB. The most is 600 MB, so cut it shorter first."));
  const h = renderHook(() => useUploads("p2"));
  const [id] = addUploads("p2", [file("a.mp4", "video/mp4")]);
  await until(() => h.now()[0]?.state === "failed");
  expect(uploadLabel(h.now()[0])).toMatch(/900 MB/);
  expect(api.post).toHaveBeenCalledTimes(1);
  api.post.mockRejectedValueOnce(no(400, "still"));
  retryUpload(id);
  await until(() => h.now()[0].error === "still");
  removeUpload(id);
});

test("offline waits instead of failing", async () => {
  let line = false;
  Object.defineProperty(navigator, "onLine", { configurable: true, get: () => line });
  api.post.mockImplementation((u) => Promise.resolve({ data: u.endsWith("/uploads") ? { id: "s", part_size: 100, parts: 1 } : { state: "done", post: {} } }));
  api.put.mockResolvedValue({});
  const h = renderHook(() => useUploads("p3"));
  addUploads("p3", [file("a.mp4", "video/mp4")]);
  await until(() => h.now()[0]?.state === "offline");
  expect(api.post).not.toHaveBeenCalled();
  line = true;
  await until(() => h.now()[0].state === "done");
});
