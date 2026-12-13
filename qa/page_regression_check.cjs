const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.PICOLO_PAGE_BASE_URL || 'http://127.0.0.1:18081';
const reportDir = path.resolve(process.env.PICOLO_REPORT_DIR || 'qa_report/handover_implementation/page_regression');
const browserPath = process.env.PLAYWRIGHT_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const routes = [
  { path: '/', title: /fieldnotes|support/i, selectors: ['#chatLauncher', '#catalog'] },
  { path: '/operator', title: /operator|support/i, selectors: ['#approvalList', '#conversationList'] },
  { path: '/ui/', title: /picolo|agent/i, selectors: ['body'] },
];

(async () => {
  fs.mkdirSync(reportDir, { recursive: true });
  const browser = await chromium.launch({ headless: true, executablePath: browserPath, args: ['--no-sandbox'] });
  const results = [];
  for (const route of routes) {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(`pageerror: ${error.message}`));
    page.on('console', message => {
      if (message.type() === 'error') errors.push(`console: ${message.text()} (${message.location().url || 'unknown source'})`);
    });
    page.on('requestfailed', request => errors.push(`requestfailed: ${request.url()} ${request.failure()?.errorText || ''}`));
    page.on('response', response => {
      if (response.status() >= 400 && !response.url().endsWith('/favicon.ico')) errors.push(`${response.status()} ${response.url()}`);
    });
    let status = null;
    let title = '';
    let body = '';
    let missing = [];
    let uiState = {};
    try {
      const response = await page.goto(`${base}${route.path}`, { waitUntil: 'domcontentloaded', timeout: 30000 });
      status = response?.status() ?? null;
      title = await page.title();
      if (route.path === '/') {
        await page.locator('#catalog .product-card').first().waitFor({ state: 'visible', timeout: 15000 });
        uiState.product_cards = await page.locator('#catalog .product-card').count();
      } else if (route.path === '/operator') {
        await page.waitForFunction(() => document.querySelector('#connectionStatus')?.textContent?.includes('Connected'), null, { timeout: 15000 });
        await page.waitForFunction(() => document.querySelectorAll('#conversationList .conversation-row').length > 0, null, { timeout: 15000 });
        uiState.connection = await page.locator('#connectionStatus').innerText();
        uiState.conversation_count = await page.locator('#conversationList .conversation-row').count();
        uiState.approval_queue = (await page.locator('#approvalList').innerText()).slice(0, 500);
        uiState.conversations = await page.locator('#conversationList').innerText();
      } else if (route.path === '/ui/') {
        await page.waitForFunction(() => document.querySelector('#healthBadge')?.textContent?.includes('API online'), null, { timeout: 15000 });
        await page.waitForFunction(() => document.querySelector('#ticketSelect')?.options?.length > 1, null, { timeout: 15000 });
        uiState.api = await page.locator('#healthBadge').innerText();
        uiState.tickets = await page.locator('#ticketSelect option').count() - 1;
      }
      body = (await page.locator('body').innerText()).slice(0, 1000);
      missing = [];
      for (const selector of route.selectors) {
        if (await page.locator(selector).count() === 0) missing.push(selector);
      }
      if (status !== 200) errors.push(`route status ${status}`);
      if (!route.title.test(title) && route.path !== '/ui/') errors.push(`unexpected title: ${title}`);
      if (missing.length) errors.push(`missing selectors: ${missing.join(', ')}`);
    } catch (error) {
      errors.push(String(error.stack || error));
      body = (await page.locator('body').innerText().catch(() => '')).slice(0, 1000);
      if (route.path === '/operator') {
        uiState.connection = await page.locator('#connectionStatus').innerText().catch(() => 'missing');
        uiState.conversation_count = await page.locator('#conversationList .conversation-row').count().catch(() => 0);
      }
    }
    results.push({ path: route.path, status, title, ui_state: uiState, missing_selectors: missing, errors, body });
    await page.close();
  }
  await browser.close();
  const report = { base_url: base, checked_at: new Date().toISOString(), passed: results.every(item => item.errors.length === 0), routes: results };
  const stamp = report.checked_at.replace(/[:.]/g, '-');
  const jsonPath = path.join(reportDir, `page_regression_${stamp}.json`);
  const mdPath = path.join(reportDir, `page_regression_${stamp}.md`);
  fs.writeFileSync(jsonPath, `${JSON.stringify(report, null, 2)}\n`, 'utf8');
  fs.writeFileSync(mdPath, `# Page Regression Check\n\n- Result: **${report.passed ? 'PASS' : 'FAIL'}**\n- Base URL: ${base}\n- Checked: ${report.checked_at}\n\n${results.map(item => `## ${item.path}\n\n- HTTP: ${item.status}\n- Title: ${item.title}\n- Errors: ${item.errors.length ? item.errors.join('; ') : 'none'}\n\n\`\`\`text\n${item.body}\n\`\`\`\n`).join('\n')}\n`, 'utf8');
  console.log(JSON.stringify({ passed: report.passed, jsonPath, mdPath, routes: results.map(({ path, status, title, errors }) => ({ path, status, title, errors })) }, null, 2));
  if (!report.passed) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
