// 重截「读标台账」页截图：事实台账 + 评审因素（带类型列）。
// 用法：
//   node shot-ledger.mjs <tender_id> <out_facts.png> <out_scores.png>
//   CHROME_EXE=... node shot-ledger.mjs ...   # playwright 的浏览器版本对不上时指定
import { chromium } from "playwright";

const BASE = process.env.ZHIBIAO_BASE || "http://127.0.0.1:8000";
const [tenderId, outFacts, outScores] = process.argv.slice(2);
if (!tenderId || !outFacts || !outScores) {
  console.error("用法：node shot-ledger.mjs <tender_id> <out_facts.png> <out_scores.png>");
  process.exit(2);
}

const browser = await chromium.launch(
  process.env.CHROME_EXE ? { executablePath: process.env.CHROME_EXE } : {},
);
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  // 台账页有轮询/SSE，networkidle 可能永远等不到；改为等表格出现
  await page.goto(`${BASE}/tenders/${tenderId}/facts`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("table.table", { timeout: 15000 });
  await page.waitForTimeout(400);
  await page.screenshot({ path: outFacts, fullPage: true });
  console.log(`已截图：${outFacts}`);

  await page.getByRole("button", { name: /评审因素/ }).click();
  await page.waitForTimeout(400);
  await page.screenshot({ path: outScores, fullPage: true });
  console.log(`已截图：${outScores}`);
} finally {
  await browser.close();
}