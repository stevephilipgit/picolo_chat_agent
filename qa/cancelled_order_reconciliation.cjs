const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.PICOLO_BASE_URL || 'http://127.0.0.1:8081';
const mock = process.env.PICOLO_MOCK_URL || 'http://127.0.0.1:8000';
const reportDir = path.resolve(process.env.PICOLO_REPORT_DIR || 'qa_report/cancelled_order_reconciliation');
const browserPath = process.env.PLAYWRIGHT_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';

(async () => {
  fs.mkdirSync(reportDir, { recursive: true });
  const report = { started_at: new Date().toISOString(), order_id: 1102, email: 'demo1@gmail.com',
    steps: [], errors: [], passed: false };
  let browser;
  try {
    const orderResponse = await fetch(`${mock}/shopify/orders/1102`);
    assert.equal(orderResponse.status, 200);
    const order = await orderResponse.json();
    assert.equal(order.cancelled, true);
    assert.equal(order.status, 'cancelled');
    report.steps.push({ name: 'legacy cancellation is projected as canonical cancelled state',
      order_status: order.status, cancelled: order.cancelled,
      underlying_fulfillment: order.fulfillment_status, underlying_carrier: order.tracking_status });

    const rejectedReship = await fetch(`${base}/operator/orders/1102/status`, {
      method: 'PATCH', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ status: 'shipped' }),
    });
    assert.equal(rejectedReship.status, 409);
    report.steps.push({ name: 'cancelled order cannot be moved back to shipped', status: rejectedReship.status });
    const callsBeforeResponse = await (await fetch(`${mock}/_calls`)).json();
    const priorCallIds = new Set(callsBeforeResponse.map(call => call.id));

    browser = await chromium.launch({ headless: true, executablePath: browserPath, args: ['--no-sandbox'] });
    const page = await browser.newPage();
    page.on('pageerror', error => report.errors.push(error.message));
    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await page.locator('#chatLauncher').click();
    await page.locator('#chatIdentityForm').waitFor({ state: 'visible' });
    await page.locator('#chatIdentityForm [name="email"]').fill('demo1@gmail.com');
    await page.locator('#chatIdentityForm [name="order_id"]').fill('1102');
    await page.locator('#chatIdentityForm button[type="submit"]').click();
    await page.locator('#chatForm').waitFor({ state: 'visible', timeout: 15000 });
    const initialContext = await page.locator('#chatOrderContext').innerText();
    assert.match(initialContext, /cancelled/i);
    assert.doesNotMatch(initialContext, /shipped|fulfilled|processing/i);
    report.steps.push({ name: 'customer chat context shows cancelled without stale carrier state', text: initialContext });

    await page.locator('#chatInput').fill('I want a refund');
    await page.locator('#sendButton').click();
    await page.waitForFunction(() => /specialist will review the refund to the original payment method/i.test(
      document.querySelector('#transcript')?.innerText || ''), null, { timeout: 30000 });
    const transcript = await page.locator('#transcript').innerText();
    assert.match(transcript, /five-business-day cancellation window/i);
    assert.match(transcript, /haven't submitted a refund/i);
    report.steps.push({ name: 'high-value cancellation refund receives CAN-3 specialist message', transcript });

    const conversationId = await page.evaluate(() => localStorage.getItem('picolo_active_conversation'));
    const detailResponse = await fetch(`${base}/operator/conversations/${encodeURIComponent(conversationId)}`);
    assert.equal(detailResponse.status, 200);
    const detail = await detailResponse.json();
    const state = detail.agent_state || {};
    assert.deepEqual(state.policy_result?.rule_ids, ['CAN-3', 'ESC-1']);
    assert.equal(state.decision?.resolution, 'escalate');
    const callsAfterResponse = await (await fetch(`${mock}/_calls`)).json();
    const writes = callsAfterResponse.filter(call => !priorCallIds.has(call.id)).map(call => call.path);
    assert.equal(writes.includes('/shopify/orders/1102/refunds'), false);
    assert.ok(writes.some(path => path === '/gorgias/tickets/700001/escalate' || path.endsWith('/escalate')));
    report.steps.push({ name: 'backend trace follows CAN-3 and ESC-1 without refund write',
      rules: state.policy_result.rule_ids, resolution: state.decision.resolution, writes });
    assert.deepEqual(report.errors, []);
    report.passed = true;
  } catch (error) {
    report.errors.push(String(error.stack || error));
  } finally {
    report.finished_at = new Date().toISOString();
    if (browser) await browser.close();
    const stamp = report.finished_at.replace(/[:.]/g, '-');
    const jsonPath = path.join(reportDir, `cancelled_order_${stamp}.json`);
    const mdPath = path.join(reportDir, `cancelled_order_${stamp}.md`);
    fs.writeFileSync(jsonPath, JSON.stringify(report, null, 2));
    fs.writeFileSync(mdPath, `# Cancelled order state and refund handling\n\n- Passed: ${report.passed}\n- Order: #${report.order_id} (${report.email})\n- Started: ${report.started_at}\n- Finished: ${report.finished_at}\n\n${report.steps.map(step => `## ${step.name}\n\n\`\`\`text\n${typeof step.transcript === 'string' ? step.transcript : JSON.stringify(step, null, 2)}\n\`\`\`\n`).join('\n')}\n## Errors\n\n${report.errors.length ? report.errors.join('\n') : 'None'}\n`);
    process.stdout.write(`${JSON.stringify({ passed: report.passed, steps: report.steps, errors: report.errors, jsonPath, mdPath }, null, 2)}\n`);
    if (!report.passed) process.exitCode = 1;
  }
})();
