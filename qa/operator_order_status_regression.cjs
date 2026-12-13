const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.PICOLO_BASE_URL || 'http://127.0.0.1:8081';
const mock = process.env.PICOLO_MOCK_URL || 'http://127.0.0.1:8000';
const reportDir = path.resolve(process.env.PICOLO_REPORT_DIR || 'qa_report/targeted_reliability');
const browserPath = process.env.PLAYWRIGHT_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';

(async () => {
  fs.mkdirSync(reportDir, { recursive: true });
  const report = { started_at: new Date().toISOString(), base_url: base, steps: [], errors: [], passed: false };
  let browser;
  try {
    const reset = await fetch(`${mock}/_reset`, { method: 'POST' });
    assert.equal(reset.status, 200, 'reset local synthetic commerce data');
    browser = await chromium.launch({ headless: true, executablePath: browserPath, args: ['--no-sandbox'] });
    const page = await browser.newPage();
    page.on('pageerror', error => report.errors.push(error.message));
    page.on('response', response => {
      if (response.status() >= 400 && !response.url().endsWith('/favicon.ico')) {
        report.errors.push(`${response.status()} ${response.url()}`);
      }
    });
    await page.goto(`${base}/operator`, { waitUntil: 'domcontentloaded' });
    await page.locator('#connectionStatus').filter({ hasText: /connected/i }).waitFor({ timeout: 15000 });
    const select = page.locator('select[aria-label="Status for order 1003"]');
    await select.waitFor({ state: 'visible', timeout: 15000 });
    assert.equal(await select.inputValue(), 'shipped');
    report.steps.push({ name: 'initial status loaded', order_id: 1003, status: await select.inputValue() });

    await select.selectOption('out_for_delivery');
    await select.locator('xpath=ancestor::form').locator('button[type="submit"]').click();
    await page.waitForFunction(() => {
      const node = document.querySelector('select[aria-label="Status for order 1003"]');
      if (!node || node.value !== 'out_for_delivery') return false;
      return fetch('/operator/orders').then(response => response.json()).then(orders =>
        orders.some(order => order.id === 1003 && order.status === 'out_for_delivery'));
    }, null, { timeout: 15000 });
    report.steps.push({ name: 'status changed in UI', order_id: 1003, status: await select.inputValue() });

    const ordersResponse = await fetch(`${base}/operator/orders`);
    assert.equal(ordersResponse.status, 200);
    const orders = await ordersResponse.json();
    const order = orders.find(item => item.id === 1003);
    assert.equal(order.status, 'out_for_delivery', 'operator readback should return changed status');
    const historyResponse = await fetch(`${mock}/shopify/operator/orders/1003/history`);
    assert.equal(historyResponse.status, 200);
    const history = await historyResponse.json();
    assert.equal(history.at(-1).new_status, 'out_for_delivery');
    report.steps.push({ name: 'backend and audit history confirm change', order_id: 1003,
      status: order.status, history_entry: history.at(-1) });

    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.locator('#connectionStatus').filter({ hasText: /connected/i }).waitFor({ timeout: 15000 });
    const reloaded = page.locator('select[aria-label="Status for order 1003"]');
    await reloaded.waitFor({ state: 'visible', timeout: 15000 });
    assert.equal(await reloaded.inputValue(), 'out_for_delivery', 'saved status should survive page reload');
    report.steps.push({ name: 'status retained after reload', order_id: 1003,
      status: await reloaded.inputValue() });
    assert.deepEqual(report.errors, []);
    report.passed = true;
  } catch (error) {
    report.errors.push(String(error.stack || error));
  } finally {
    report.finished_at = new Date().toISOString();
    if (browser) await browser.close();
    const stamp = report.finished_at.replace(/[:.]/g, '-');
    const jsonPath = path.join(reportDir, `operator_status_${stamp}.json`);
    const mdPath = path.join(reportDir, `operator_status_${stamp}.md`);
    fs.writeFileSync(jsonPath, JSON.stringify(report, null, 2));
    fs.writeFileSync(mdPath, `# Operator order status persistence\n\n- Passed: ${report.passed}\n- Started: ${report.started_at}\n- Finished: ${report.finished_at}\n\n${report.steps.map(step => `- ${step.name}: order #${step.order_id} → ${step.status}`).join('\n')}\n\nErrors: ${report.errors.length ? report.errors.join('\n') : 'none'}\n`);
    process.stdout.write(`${JSON.stringify({ passed: report.passed, steps: report.steps, errors: report.errors, jsonPath, mdPath }, null, 2)}\n`);
    if (!report.passed) process.exitCode = 1;
  }
})();
