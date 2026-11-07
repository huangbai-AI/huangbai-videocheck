import { catalog, lessons, projectTitle } from "./data.js";
const json = (value, status = 200) =>
  Response.json(value, { status, headers: { "Cache-Control": "no-store" } });
const esc = (value) =>
  String(value).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );

const feishuDocumentUrl =
  /(https:\/\/(?:[a-z0-9-]+\.)?(?:feishu\.cn|larksuite\.com)\/(?:docx|wiki)\/[a-z0-9]+(?:#[a-z0-9_-]+)?)(?![a-z0-9_\/?#=&%-])/gi;
function renderComment(text) {
  const parts = String(text).split(feishuDocumentUrl);
  return parts
    .map((part, index) => {
      const safeText = esc(part);
      if (index % 2 === 0) return safeText;
      return `<a href="${safeText}" target="_blank" rel="noopener noreferrer">${safeText}</a>`;
    })
    .join("");
}

const stamp = (t) => {
  const n = Math.round(t * 100);
  return `${String(Math.floor(n / 6000)).padStart(2, "0")}:${String(Math.floor(n / 100) % 60).padStart(2, "0")}.${String(n % 100).padStart(2, "0")}`;
};
const validLesson = (id) => Object.hasOwn(lessons, id);
const resolution = (n) => (n.resolved === true ? "已修改" : "未修改");
const ordered = (notes) =>
  notes
    .filter((n) => !n.deleted)
    .map((n) => ({ ...n, resolved: n.resolved === true }))
    .sort((a, b) => a.time - b.time || a.created_at - b.created_at);

export class ReviewRoom {
  constructor(ctx) {
    this.ctx = ctx;
    ctx.blockConcurrencyWhile(async () => {
      this.csrf = await ctx.storage.get("csrf");
      if (!this.csrf) {
        this.csrf = crypto.randomUUID();
        await ctx.storage.put("csrf", this.csrf);
      }
    });
  }
  async list(id = "") {
    return [
      ...(
        await this.ctx.storage.list({
          prefix: id ? `comment:${id}:` : "comment:",
        })
      ).entries(),
    ];
  }
  async fetch(request) {
    const u = new URL(request.url);
    const match = u.pathname.match(/^\/lesson\/(\d{2})(\/.*)$/);
    if (request.method === "GET" && u.pathname.startsWith("/api/")) {
      const notes = Object.fromEntries(catalog.map((c) => [c.id, []]));
      for (const [k, n] of await this.list())
        if (!n.deleted) notes[k.split(":")[1]].push(n);
      if (u.pathname === "/api/catalog")
        return json({
          app: "videocheck-online-review",
          title: projectTitle,
          courses: catalog.map((c) => ({
            ...c,
            count: notes[c.id].length,
            rows: lessons[c.id].segments.length,
          })),
        });
      if (u.pathname === "/api/export")
        return json({
          courses: catalog.map((c) => ({
            id: c.id,
            title: c.title,
            comments: ordered(notes[c.id]),
          })),
        });
      if (u.pathname === "/api/export.csv") {
        const cell = (s) => {
          s = String(s);
          if (/^[\t\r]|^\s*[=+@-]/.test(s)) s = "'" + s;
          return '"' + s.replaceAll('"', '""') + '"';
        };
        const out = [["课程", "时间", "对应口播", "修改意见", "状态"]];
        for (const c of catalog)
          for (const n of ordered(notes[c.id]))
            out.push([
              c.title,
              stamp(n.time),
              lessons[c.id].segments[n.row_index]?.text ?? "",
              n.text,
              resolution(n),
            ]);
        return new Response(
          "\ufeff" +
            out.map((r) => r.map(cell).join(",")).join("\r\n") +
            "\r\n",
          {
            headers: {
              "Content-Type": "text/csv; charset=utf-8",
              "Content-Disposition":
                "attachment; filename*=UTF-8''" +
                encodeURIComponent("全部批注.csv"),
              "Cache-Control": "no-store",
            },
          },
        );
      }
    }
    if (!match || !validLesson(match[1])) return json({ error: "未找到" }, 404);
    const [, id, path] = match,
      lesson = lessons[id];
    if (request.method === "GET") {
      if (!["/report", "/api/state", "/api/export"].includes(path))
        return json({ error: "未找到" }, 404);
      const out = {
        ...lesson,
        documentUrl: "",
        health: { connected: true },
        comments: ordered((await this.list(id)).map(([, n]) => n)),
      };
      if (path === "/report") return storyboard(out);
      if (path === "/api/state") out.csrf = this.csrf;
      return json(out);
    }
    if (
      request.method !== "POST" ||
      !["/api/comments", "/api/delete", "/api/status"].includes(path)
    )
      return json({ error: "不支持此操作" }, 405);
    if (
      request.headers.get("Origin") !== u.origin ||
      request.headers.get("X-Review-Token") !== this.csrf ||
      !request.headers.get("Content-Type")?.startsWith("application/json")
    )
      return json({ error: "请刷新页面后重试" }, 403);
    if (Number(request.headers.get("Content-Length") || 0) > 24000)
      return json({ error: "内容过长" }, 400);
    let b;
    try {
      const raw = await request.text();
      if (raw.length > 20000) return json({ error: "内容过长" }, 400);
      b = JSON.parse(raw);
      if (!b || typeof b !== "object") throw Error();
    } catch {
      return json({ error: "请求内容无效" }, 400);
    }
    if (typeof b.id !== "string" || !/^[a-f0-9]{32}$/.test(b.id))
      return json({ error: "批注编号无效" }, 400);
    const key = `comment:${id}:${b.id}`;
    return this.ctx.storage.transaction(async (txn) => {
      const old = await txn.get(key);
      const now = Date.now() / 1000;
      if (path === "/api/delete") {
        if (!old || old.deleted) return json({ error: "未找到批注" }, 404);
        if (old.version !== b.version)
          return json({ error: "批注已更新，请刷新后再删除" }, 409);
        await txn.put(key, {
          id: b.id,
          deleted: 1,
          version: old.version + 1,
          updated_at: now,
        });
        return json({ ok: true });
      }
      if (path === "/api/status") {
        if (!old || old.deleted) return json({ error: "未找到批注" }, 404);
        if (typeof b.resolved !== "boolean")
          return json({ error: "请选择修改状态" }, 400);
        if ((old.resolved === true) === b.resolved)
          return json({ ok: true, note: { ...old, resolved: b.resolved } });
        if (old.version !== b.version)
          return json({ error: "批注已更新，请刷新后再设置状态" }, 409);
        const n = {
          ...old,
          resolved: b.resolved,
          version: old.version + 1,
          synced_version: old.version + 1,
          updated_at: now,
        };
        await txn.put(key, n);
        return json({ ok: true, note: n });
      }
      if (
        typeof b.text !== "string" ||
        !b.text.trim() ||
        b.text.trim().length > 4000
      )
        return json({ error: "请输入 1–4000 字的修改意见" }, 400);
      const text = b.text.trim();
      let n;
      if (old) {
        if (
          !old.deleted &&
          b.version == null &&
          old.text === text &&
          old.time === b.time
        )
          return json({ ok: true });
        if (old.deleted || old.version !== b.version)
          return json({ error: "批注已更新或删除，请刷新后重试" }, 409);
        n = { ...old, text, version: old.version + 1, updated_at: now };
      } else {
        if (
          typeof b.time !== "number" ||
          !Number.isFinite(b.time) ||
          b.time < 0 ||
          b.time > lesson.duration
        )
          return json({ error: "时间超出视频范围" }, 400);
        const row = lesson.segments.findIndex(
          (r) => b.time >= r.start && b.time < r.end,
        );
        n = {
          id: b.id,
          time: b.time,
          row_index: row < 0 ? lesson.segments.length - 1 : row,
          text,
          deleted: 0,
          resolved: false,
          version: 1,
          created_at: now,
          updated_at: now,
        };
      }
      n.status = "synced";
      n.synced_version = n.version;
      n.error = "";
      await txn.put(key, n);
      return json({ ok: true });
    });
  }
}
function storyboard(state) {
  const rows = state.segments
    .map((r, i) => {
      const notes = state.comments
        .filter((n) => n.row_index === i)
        .map(
          (n) =>
            `<p><b>${stamp(n.time)}</b> <small style='color:${n.resolved ? "#356341" : "#77572e"}'>${resolution(n)}</small> ${renderComment(n.text)}</p>`,
        )
        .join("");
      return `<tr><td><a href='./#t=${r.start}'>${esc(r.time_label)}</a></td><td><p>${esc(r.text)}</p><img src='screenshots/${String(i + 1).padStart(4, "0")}.jpg' width='480' loading='lazy' alt='第 ${i + 1} 段画面'></td><td>${notes}</td></tr>`;
    })
    .join("");
  return new Response(
    `<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>${esc(state.title)} · 分镜表</title><style>body{margin:16px;background:#f6f5f0;color:#282b25;font:15px/1.6 system-ui,sans-serif}table{border-collapse:collapse;width:min(100%,1100px);margin:auto;table-layout:fixed}th,td{text-align:left;vertical-align:top;padding:12px;border:1px solid #d9ddd0;overflow-wrap:anywhere}th{position:sticky;top:0;background:#edefe5}th:first-child{width:18%}th:nth-child(2){width:53%}p{margin:0 0 8px;white-space:pre-wrap}a{color:#526b36}img{max-width:100%;height:auto;border-radius:5px;display:block}</style><table><thead><tr><th>时间段</th><th>口播内容和当前画面截图</th><th>修改意见</th></tr></thead><tbody>${rows}</tbody></table></html>`,
    {
      headers: {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      },
    },
  );
}
function secure(response, path) {
  const h = new Headers(response.headers);
  h.set("X-Robots-Tag", "noindex, nofollow");
  h.set("Referrer-Policy", "no-referrer");
  h.set("X-Content-Type-Options", "nosniff");
  if (path.endsWith(".m3u8"))
    h.set("Content-Type", "application/vnd.apple.mpegurl");
  if (path.endsWith(".ts")) h.set("Content-Type", "video/mp2t");
  if (path.endsWith(".js"))
    h.set("Content-Type", "text/javascript; charset=utf-8");
  if (h.get("Content-Type")?.includes("text/html"))
    h.set(
      "Content-Security-Policy",
      "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self' blob:; worker-src 'self' blob:; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; object-src 'none'",
    );
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers: h,
  });
}
export default {
  async fetch(request, env) {
    const u = new URL(request.url),
      prefix = env.REVIEW_KEY?.length >= 24 ? "/r/" + env.REVIEW_KEY : null;
    if (
      !prefix ||
      !(u.pathname === prefix || u.pathname.startsWith(prefix + "/"))
    )
      return secure(
        new Response("请用分享链接打开视频批注网站。", {
          status: 404,
          headers: {
            "Content-Type": "text/plain; charset=utf-8",
            "Cache-Control": "no-store",
          },
        }),
        "",
      );
    if (u.pathname === prefix) {
      u.pathname += "/";
      return secure(Response.redirect(u.href, 302), "");
    }
    const path = u.pathname.slice(prefix.length);
    u.pathname = path;
    const m = path.match(/^\/lesson\/(\d{2})(\/.*)$/);
    if (m && !validLesson(m[1]))
      return secure(json({ error: "未找到课程" }, 404), path);
    if (
      path.startsWith("/api/") ||
      (m && (m[2].startsWith("/api/") || m[2] === "/report"))
    )
      return secure(
        await env.ROOM.get(env.ROOM.idFromName("videocheck-review")).fetch(
          new Request(u, request),
        ),
        path,
      );
    if (!["GET", "HEAD"].includes(request.method))
      return secure(json({ error: "不支持此操作" }, 405), path);
    if (path === "/" || (m && m[2] === "/")) u.pathname += "index.html";
    return secure(await env.ASSETS.fetch(new Request(u, request)), u.pathname);
  },
};
