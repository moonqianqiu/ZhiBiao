// 重截「标书体检」页截图：上传一份 docx → 打开页面 → 整页截图 → 删掉这条记录。
// 用法：
//   node shot-bidcheck.mjs <docx 路径> <输出 png 路径> [关联的招标文件 id]
//   CHROME_EXE=... node shot-bidcheck.mjs ...   # playwright 的浏览器版本对不上时指定
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = process.env.ZHIBIAO_BASE || "http://127.0.0.1:8000";
const [docxPath, outPath, tenderId] = process.argv.slice(2);
if (!docxPath || !outPath) {
  console.error("用法：node shot-bidcheck.mjs <docx> <out.png> [tender_id]");
  process.exit(2);
}

const form = new FormData();
form.append("file", new Blob([fs.readFileSync(docxPath)]), docxPath.split(/[\\/]/).pop());
if (tenderId) form.append("tender_id", tenderId);
const res = await fetch(`${BASE}/api/bidcheck`, { method: "POST", body: form });
if (res.status !== 201) {
  console.error(`上传失败 ${res.status}：${await res.text()}`);
  process.exit(1);
}
const doc = await res.json();
console.log(`体检记录 ${doc.id}：${doc.sections} 章 / ${doc.chars} 字 / ${doc.stats.pages} 页`);

const browser = await chromium.launch(
  process.env.CHROME_EXE ? { executablePath: process.env.CHROME_EXE } : {},
);
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.goto(`${BASE}/bidcheck`, { waitUntil: "networkidle" });
  await page.waitForSelector("table.table", { timeout: 15000 });
  if (tenderId) {
    // 记录本身是带 tender_id 传上去的，这里把下拉也选上，免得截图里“不关联”和“已对照”打架
    await page.selectOption("select", tenderId).catch(() => {});
  }
  await page.waitForTimeout(600);
  await page.screenshot({ path: outPath, fullPage: true });
  console.log(`已截图：${outPath}`);
} finally {
  await browser.close();
  await fetch(`${BASE}/api/bidcheck/${doc.id}`, { method: "DELETE" });
  console.log("已删除这条体检记录");
}