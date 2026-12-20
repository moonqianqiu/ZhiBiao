// 智标页面级冒烟：默认只读（不动演示数据）；--full 走上传 → 全流程 → 检查 → 删除（无人值守，跑完自清）。
// --bidcheck 单独跑体检链路：上传 demo/fixtures 里的仿真标书 → 校验结论与渲染缓存 → 删记录。
// 用法：
//   node smoke.mjs                       # 只读冒烟，~30 秒
//   node smoke.mjs --full                # 需 ZHIBIAO_PDF 指向一份 PDF，约 5–10 分钟
//   node smoke.mjs --bidcheck            # 体检链路，~1 分钟（第二次上传验渲染缓存命中）
//   ZHIBIAO_BASE=http://127.0.0.1:8010 node smoke.mjs
import { chromium } from "playwright";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const BASE = process.env.ZHIBIAO_BASE || "http://127.0.0.1:8000";
const LOGIN_USER = process.env.ZHIBIAO_USER || "admin";
const LOGIN_PASSWORD = process.env.ZHIBIAO_PASSWORD || "Zhibiao@2026";
const FULL = process.argv.includes("--full");
const BIDCHECK = process.argv.includes("--bidcheck");
const HERE = path.dirname(fileURLToPath(import.meta.url));
const failures = [];
let passed = 0;

function ok(name, cond, detail = "") {
  if (cond) {
    passed++;
    console.log("ok  -", name);
  } else {
    failures.push(`${name}${detail ? " :: " + detail : ""}`);
    console.log("FAIL-", name, detail);
  }
}

let sessionCookie = "";
let currentUser = null;

function withCookie(init = {}) {
  const headers = new Headers(init.headers || {});
  if (sessionCookie) headers.set("Cookie", sessionCookie);
  return { ...init, headers };
}

async function rawFetch(url, init) {
  return fetch(url, withCookie(init));
}

function captureCookie(res) {
  const values = typeof res.headers.getSetCookie === "function"
    ? res.headers.getSetCookie()
    : [res.headers.get("set-cookie")].filter(Boolean);
  for (const raw of values) {
    const first = String(raw).split(";")[0];
    if (first.startsWith("zb_session=")) sessionCookie = first;
  }
}

async function ensureLogin() {
  const statusRes = await fetch(`${BASE}/api/auth/status`);
  const status = await statusRes.json();
  let res;
  if (!status.initialized) {
    res = await fetch(`${BASE}/api/auth/bootstrap`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: LOGIN_USER,
        password: LOGIN_PASSWORD,
        display_name: "系统管理员",
      }),
    });
  } else {
    res = await fetch(`${BASE}/api/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: LOGIN_USER, password: LOGIN_PASSWORD }),
    });
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(
      `登录失败（${res.status}）：${body?.detail?.message || JSON.stringify(body)}；请设置 ZHIBIAO_USER / ZHIBIAO_PASSWORD`,
    );
  }
  captureCookie(res);
  if (!sessionCookie) throw new Error("登录成功但响应里没有 zb_session Cookie");
  currentUser = body.user || null;
}

async function api(path, init) {
  const res = await rawFetch(`${BASE}/api${path}`, init);
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
  return res.json();
}

await ensureLogin();
ok("登录会话建立", Boolean(sessionCookie) && Boolean(currentUser), currentUser ? currentUser.username : "");

// ---- API 冒烟 ----
const health = await api("/health");
ok("health 正常", health.status === "ok");

const tenders = await api("/tenders");
ok("项目列表非空", tenders.length >= 1, "空列表");
const demo = tenders.find((t) => t.page_count > 0) ?? tenders[0];
ok("找到演示项目", Boolean(demo));
if (!demo) {
  console.error("没有可用的项目，先上传一份 PDF 再跑冒烟");
  process.exit(1);
}

const [issues, sections, facts, history] = await Promise.all([
  api(`/tenders/${demo.id}/issues`),
  api(`/tenders/${demo.id}/sections`),
  api(`/tenders/${demo.id}/facts`),
  api(`/tenders/${demo.id}/export/history`),
]);
ok("24 条检查齐全", issues.items.length === 24, `实得 ${issues.items.length}`);
ok(
  "三态统计自洽",
  issues.stats.pass_ + issues.stats.must_fix + issues.stats.unverifiable === 24,
  JSON.stringify(issues.stats),
);
ok("章节非空", sections.length >= 1, `实得 ${sections.length}`);
ok("台账非空", facts.length >= 1, `实得 ${facts.length}`);
ok("导出历史是数组", Array.isArray(history.items));

const docsList = await api(`/tenders/${demo.id}/documents`);
ok("附件列表接口可用", Array.isArray(docsList));
const consistency = await api(`/tenders/${demo.id}/clarify-consistency`);
ok(
  "跨文件一致性对账接口可用",
  typeof consistency.summary === "object" && Array.isArray(consistency.items),
);

const report = await rawFetch(`${BASE}/api/tenders/${demo.id}/check/report`);
const reportBytes = new Uint8Array(await report.arrayBuffer());
ok("自查表可导出", report.status === 200, `实得 ${report.status}`);
ok(
  "自查表是真 docx（PK 魔数）",
  reportBytes[0] === 0x50 && reportBytes[1] === 0x4b && reportBytes.length > 5000,
  `长度 ${reportBytes.length}`,
);

// ---- 页面冒烟 ----
const browser = await chromium.launch(
  process.env.CHROME_EXE ? { executablePath: process.env.CHROME_EXE } : {},
);
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const cookieValue = sessionCookie.replace(/^zb_session=/, "");
await context.addCookies([{ name: "zb_session", value: cookieValue, url: BASE }]);
const page = await context.newPage();
const pageErrors = [];
page.on("pageerror", (e) => pageErrors.push(e.message));

async function visit(path, name, check) {
  await page.goto(`${BASE}${path}`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(700);
  const text = await page.locator("body").innerText();
  ok(`${name} 无错误提示`, !/加载失败|Failed to fetch|请求失败/.test(text));
  await check();
}

await visit("/", "首页", async () => {
  ok("首页列出项目", (await page.locator("a[href^='/tenders/']").count()) >= 1);
  ok("顶栏显示当前用户", (await page.locator(".user-menu").count()) === 1);
  ok("有退出登录按钮", (await page.locator(".user-logout").count()) === 1);
});

await visit("/monitor", "用量与审计", async () => {
  await page.waitForSelector(".monitor-cards", { timeout: 15000 });
  const heads = await page.locator(".audit-table thead th").allInnerTexts();
  ok("审计表有操作人列", heads.includes("操作人"), heads.join(","));
  ok("用量看板有按用户区块", (await page.getByText("按用户用量").count()) >= 1);
});

if (currentUser?.role === "admin") {
  await visit("/users", "用户管理", async () => {
    ok("用户管理页有账号表", (await page.locator(".users-table").count()) === 1);
    ok("用户管理页有新建账号表单", (await page.locator(".users-create-form").count()) === 1);
  });
}

await visit(`/tenders/${demo.id}/facts`, "台账页", async () => {
  ok("台账页有表格", (await page.locator("table").count()) >= 1);
});

await visit(`/tenders/${demo.id}/outline`, "大纲页", async () => {
  ok("大纲页有左右分栏", (await page.locator(".outline-workspace").count()) === 1);
  ok("大纲页有章节目录", (await page.locator(".outline-tree li").count()) >= 1);
  ok("大纲页默认选中一章", (await page.locator(".outline-tree li.open").count()) === 1);
  ok("项目导航五项（总览/读标/大纲/检查/导出）", (await page.locator(".flow-nav .flow-step").count()) === 5);
  ok("不再显示下一步按钮", (await page.locator(".flow-next").count()) === 0);
});

await visit(`/tenders/${demo.id}/check`, "检查页", async () => {
  ok("统计卡四格", (await page.locator(".stat-row .stat").count()) === 4);
  ok("检查子页签五个", (await page.locator(".subtab-bar .subtab").count()) === 5);
  await page.waitForSelector(".anonymity-panel .anon-stats", { timeout: 15000 });
  ok("暗标自检面板四格", (await page.locator(".anonymity-panel .anon-stat").count()) === 4);
  ok("暗标自检九项", (await page.locator(".anonymity-panel .anon-item").count()) === 9);

  await page.locator(".subtab-bar .subtab", { hasText: "AI 审查" }).click();
  await page.locator(".review-panel").waitFor({ timeout: 10000 });
  ok("AI 审查面板在", (await page.locator(".review-panel").count()) === 1);
  ok(
    "AI 审查提供手动触发按钮",
    (await page.locator(".review-panel .review-head button").count()) === 1,
  );

  // R21/R24 这类聚合规则：位置清单能展开，点「去这一章」落到大纲对应章
  const locs = page.locator(".issue-locs summary").first();
  if ((await locs.count()) > 0) {
    await locs.click();
    const go = page.getByRole("link", { name: "去这一章" }).first();
    ok("位置清单可展开并给出去章链接", (await go.count()) >= 1);
    const href = await go.getAttribute("href");
    if (href) {
      await page.goto(`${BASE}${href}`, { waitUntil: "domcontentloaded" });
      await page.waitForTimeout(1200);
      ok("跳转后大纲自动选中该章", (await page.locator(".outline-tree li.open").count()) === 1);
    } else {
      ok("跳转后大纲自动选中该章", false, "链接没有 href");
    }
  } else {
    ok("位置清单可展开并给出去章链接", true, "无聚合规则，跳过");
    ok("跳转后大纲自动选中该章", true, "无聚合规则，跳过");
  }

  });

await visit(`/tenders/${demo.id}/export`, "导出页", async () => {
  await page.getByRole("button", { name: /导出 docx/ }).waitFor({ timeout: 10000 });
  ok("导出按钮在", (await page.getByRole("button", { name: /导出 docx/ }).count()) === 1);
  ok(
    "自查表入口在",
    (await page.getByRole("link", { name: "导出自查表" }).count()) === 1,
  );
  const summary = page.locator(".export-history summary");
  if ((await summary.count()) > 0) {
    const listVisible = await page.locator(".export-history ul").isVisible();
    if (!listVisible) await summary.click();
    ok("导出历史可展开", await page.locator(".export-history ul").isVisible());
    ok("历史行可删除", (await page.locator(".export-history li button").count()) >= 1);
  } else {
    ok("导出历史（暂无成品时隐藏）", true);
  }
});

await visit(`/tenders/${demo.id}/facts?tab=matrix`, "响应矩阵", async () => {
  await page.waitForSelector(".matrix-stats", { timeout: 15000 });
  ok("响应矩阵统计四卡", (await page.locator(".matrix-stat").count()) === 4);
  ok("响应矩阵有行", (await page.locator(".matrix-table tbody tr").count()) >= 1);
});

await visit(`/tenders/${demo.id}/overview`, "项目总览", async () => {
  await page.waitForSelector(".decision-hero", { timeout: 20000 });
  ok("项目总览 KPI 六卡", (await page.locator(".decision-kpis .dk").count()) === 6);
  ok("项目总览有 AI 参与摘要", (await page.locator(".ai-summary-grid > div").count()) === 4);
  ok("项目总览有澄清对账卡", (await page.locator(".clarify-summary > div").count()) === 4);
  ok("项目总览台账或空态", (await page.locator(".fact-grid > div, .empty").count()) >= 1);
});

await visit(`/tenders/${demo.id}/facts?tab=documents`, "澄清与更正（读标要求子页签）", async () => {
  await page.waitForSelector(".doc-upload", { timeout: 15000 });
  ok("附件页有上传区", (await page.locator(".doc-upload select").count()) === 1);
  ok("附件页有附件表或空态", (await page.locator("table, .empty").count()) >= 1);
  ok("跨文件一致性区块在", (await page.getByText("跨文件一致性").count()) >= 1);
  const firstPage = page.getByRole("button", { name: "看第 1 页" }).first();
  if ((await firstPage.count()) > 0) {
    await firstPage.click();
    await page.waitForSelector(".doc-preview-text", { timeout: 15000 });
    ok("附件原文弹窗可打开", (await page.locator(".doc-preview").count()) === 1);
    await page.getByRole("button", { name: "关闭" }).click();
  } else {
    ok("附件原文弹窗可打开", true, "暂无已解析附件，跳过");
  }
});

await visit("/materials", "素材库", async () => {
  ok("素材库有表格", (await page.locator("table").count()) >= 1);
});

await visit("/bidder", "投标人资料", async () => {
  ok("投标人资料有表单控件", (await page.locator("input, form").count()) >= 1);
});

await visit("/recycle", "回收站", async () => {
  ok(
    "回收站有表格或空态",
    (await page.locator("table, .empty").count()) >= 1,
  );
});

const bidDocs = await api("/bidcheck");
ok("体检记录接口可用", Array.isArray(bidDocs));
await visit("/bidcheck", "标书体检", async () => {
  ok("体检页有上传区", (await page.locator(".dropzone").count()) === 1);
  ok(
    "体检页有记录表或空态",
    (await page.locator("table, .empty").count()) >= 1,
  );
});

ok("页面无 JS 异常", pageErrors.length === 0, pageErrors.join(" | "));

// ---- 可选：体检链路（无人值守，上传仿真标书 → 校验 → 删记录） ----
if (BIDCHECK) {
  const sample = path.join(HERE, "..", "demo", "fixtures", "C_图片章_投标文件.docx");
  const created = [];
  try {
    ok("体检样本存在", fs.existsSync(sample), sample);
    if (fs.existsSync(sample)) {
      const bytes = fs.readFileSync(sample);
      // 渲染缓存落在仓库 data/cache/render/<sha256>-<backend>.pdf；先删掉这份样本的缓存，
      // 否则手工跑过体检后再跑冒烟，“首次上传应为 miss”会失败
      const cacheDir = path.join(HERE, "..", "data", "cache", "render");
      const digest = createHash("sha256").update(bytes).digest("hex");
      if (fs.existsSync(cacheDir)) {
        for (const name of fs.readdirSync(cacheDir)) {
          if (name.startsWith(digest)) {
            fs.rmSync(path.join(cacheDir, name), { force: true });
          }
        }
      }

      async function upload(linked) {
        const form = new FormData();
        form.append("file", new Blob([bytes]), path.basename(sample));
        if (linked) form.append("tender_id", demo.id);
        const res = await rawFetch(`${BASE}/api/bidcheck`, { method: "POST", body: form });
        const body = await res.json().catch(() => ({}));
        if (res.status !== 201) throw new Error(`上传体检 ${res.status} ${JSON.stringify(body)}`);
        created.push(body.id);
        return body;
      }

      const first = await upload(false);
      const st = first.stats ?? {};
      ok("体检建了记录", typeof first.id === "string");
      ok("切章数正确（19 章）", first.sections === 19, `实得 ${first.sections}`);
      ok("渲染出页数", st.pages > 0, `pages=${st.pages} note=${st.page_note ?? ""}`);
      ok("页码取自页脚", st.page_source === "footer", String(st.page_source));
      ok(
        "三态自洽",
        (st.pass ?? 0) + (st.must_fix ?? 0) + (st.unverifiable ?? 0) === first.issues.length,
        JSON.stringify({ pass: st.pass, must: st.must_fix, unv: st.unverifiable, n: first.issues.length }),
      );
      ok("首次渲染是 miss", st.render_cache === "miss", String(st.render_cache));
      ok("体检带暗标自检结果", Array.isArray(st.anonymity?.items) && st.anonymity.items.length >= 9);
      ok(
        "红章检出 3 章",
        Array.isArray(st.sealed_sections) && st.sealed_sections.length === 3,
        JSON.stringify(st.sealed_sections),
      );
      const r21 = first.issues.find((i) => i.rule_id === "R21");
      ok(
        "R21 抵扣了盖章章",
        Boolean(r21) && r21.message.includes("已检出印章"),
        r21?.message ?? "缺少 R21",
      );

      const second = await upload(false);
      ok(
        "同文件第二次命中渲染缓存",
        second.stats?.render_cache === "hit",
        String(second.stats?.render_cache),
      );

      const linked = await upload(true);
      ok("可对照招标文件体检", linked.stats?.linked === true);
      const r03 = linked.issues.filter((i) => i.rule_id === "R03");
      ok("对照后 R03 有结论", r03.length >= 1, `实得 ${r03.length}`);
      ok(
        "否决条款不再进 R03（报价唯一性）",
        !r03.some((i) => String(i.message).includes("报价唯一性")),
        r03.map((i) => `${i.state}:${i.message}`).join("；"),
      );
      ok(
        "有分值却未覆盖的评分项仍判必须修",
        r03.some((i) => i.state === "must_fix" && String(i.message).includes("产品选型")),
        r03.filter((i) => i.state === "must_fix").map((i) => i.message).join("；"),
      );

      const readBack = await api(`/bidcheck/${first.id}`);
      ok("体检记录可回读", readBack.id === first.id);

      for (const id of created.splice(0)) {
        const res = await rawFetch(`${BASE}/api/bidcheck/${id}`, { method: "DELETE" });
        ok(`删除体检记录 ${id.slice(0, 8)}`, res.status === 204, `实得 ${res.status}`);
      }
      const gone = await rawFetch(`${BASE}/api/bidcheck/${first.id}`);
      ok("删除后再访问是 404", gone.status === 404, `实得 ${gone.status}`);
    }
  } finally {
    for (const id of created.splice(0)) {
      try {
        await rawFetch(`${BASE}/api/bidcheck/${id}`, { method: "DELETE" });
        console.log(`已清理未删干净的体检记录：${id}`);
      } catch (e) {
        console.error(`清理体检记录失败，请手工删 ${id}：${e.message}`);
      }
    }
  }
}

// ---- 可选：全链路（无人值守：跑完自清，失败也清） ----
if (FULL) {
  const src = process.env.ZHIBIAO_PDF;
  if (!src || !fs.existsSync(src)) {
    ok("--full 需要 ZHIBIAO_PDF 指向一份 PDF", false);
  } else {
    let created = null;
    try {
      const name = `e2e-${Date.now()}.pdf`;
      const form = new FormData();
      form.append("file", new Blob([fs.readFileSync(src)], { type: "application/pdf" }), name);
      const up = await (await rawFetch(`${BASE}/api/tenders`, { method: "POST", body: form })).json();
      created = up.tender.id;
      console.log(`新项目 ${created}，任务 ${up.job.id}`);

      const t0 = Date.now();
      let job = null;
      while (Date.now() - t0 < 20 * 60 * 1000) {
        await new Promise((r) => setTimeout(r, 5000));
        job = await api(`/jobs/${up.job.id}`);
        if (["done", "failed", "cancelled"].includes(job.status)) break;
      }
      ok("全链路任务完成", job?.status === "done", `${job?.status} ${job?.error ?? ""}`);
      const st = await api(`/tenders/${created}/issues`);
      ok("全链路 24 条检查", st.items.length === 24, `实得 ${st.items.length}`);
      ok("全链路允许导出", st.stats.can_export === true, JSON.stringify(st.stats));

      const rep = await rawFetch(`${BASE}/api/tenders/${created}/check/report`);
      ok("全链路自查表可导出", rep.status === 200, `实得 ${rep.status}`);
      await rep.arrayBuffer();

      const del = await api(`/tenders/${created}?purge=true`, { method: "DELETE" });
      ok("彻底删除新建项目", del.deleted === true && del.purged === true, JSON.stringify(del));
      const list = await api("/tenders");
      ok(
        "删除后列表恢复",
        !list.some((t) => t.id === created),
        `列表仍有 ${created}`,
      );
      const bin = await api("/tenders/recycle-bin");
      ok(
        "回收站没有残留",
        !bin.items.some((t) => t.id === created),
        `回收站仍有 ${created}`,
      );
      const gone = await rawFetch(`${BASE}/api/tenders/${created}`);
      ok("删除后再访问是 404", gone.status === 404, `实得 ${gone.status}`);
      created = null;
    } finally {
      if (created) {
        try {
          await api(`/tenders/${created}?purge=true`, { method: "DELETE" });
          console.log(`已清理未删干净的项目：${created}`);
        } catch (e) {
          console.error(`清理失败，请手工删 ${created}：${e.message}`);
        }
      }
    }
  }
}

await browser.close();
console.log(`\n${passed} 项通过，${failures.length} 项失败`);
if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
