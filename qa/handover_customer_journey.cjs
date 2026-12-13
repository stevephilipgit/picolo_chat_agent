const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.PICOLO_BASE_URL || 'http://127.0.0.1:18201';
const mockBase = process.env.PICOLO_MOCK_URL || 'http://127.0.0.1:18200';
const reportDir = path.resolve(process.env.PICOLO_REPORT_DIR || '../qa_report/handover_implementation');
const email = process.env.PICOLO_TEST_EMAIL || 'b1@gmail.com';
const orderId = Number(process.env.PICOLO_TEST_ORDER_ID || 1103);
const startedAt = new Date();
const stamp = startedAt.toISOString().replace(/[:.]/g, '-');
const steps = [];
const browserErrors = [];
const safeJson = value => JSON.stringify(value, null, 2);

async function json(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${response.status} ${url}`);
  return response.json();
}

(async () => {
  fs.mkdirSync(reportDir, { recursive: true });
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.PLAYWRIGHT_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    args: ['--no-sandbox'],
  });
  const page = await browser.newPage();
  page.on('pageerror', error => browserErrors.push(error.message));
  page.on('response', response => {
    if (response.status() >= 400 && !response.url().endsWith('/favicon.ico')) {
      browserErrors.push(`${response.status()} ${response.url()}`);
    }
  });
  let failure;
  let conversationId;
  let initialMockCalls = [];
  let initialOrder;
  try {
    const health = await json(`${base}/health`);
    if (health.status !== 'ok') throw new Error('Agent health check failed.');
    initialOrder = await json(`${mockBase}/shopify/orders/${orderId}`);
    initialMockCalls = await json(`${mockBase}/_calls`);
    const lastWriteId = initialMockCalls.reduce((value, item) => Math.max(value, item.id), 0);
    steps.push({ type: 'baseline', health, order: initialOrder, initial_write_call_id: lastWriteId });

    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await page.locator('#chatLauncher').click();
    await page.locator('#chatIdentityForm').waitFor({ state: 'visible' });
    await page.locator('#chatIdentityForm [name="email"]').fill(email);
    await page.locator('#chatIdentityForm [name="order_id"]').fill(String(orderId));
    await page.locator('#chatIdentityForm button[type="submit"]').click();
    await page.locator('#chatForm').waitFor({ state: 'visible', timeout: 15000 });
    conversationId = await page.evaluate(() => localStorage.getItem('picolo_active_conversation'));
    if (!conversationId) throw new Error('UI did not create a support conversation.');

    const messages = process.env.PICOLO_TEST_MESSAGES
      ? JSON.parse(process.env.PICOLO_TEST_MESSAGES)
      : [
      'hii',
      'is my order shipped',
      'in how many business days will i recieve my order',
      'can you cancel my order',
      `can you cancel my order ${orderId}`,
      'i want to replace the softline throw product',
      ];
    for (const body of messages) {
      const oldReplyCount = await page.locator('#transcript .message:not(.user)').count();
      await page.locator('#chatInput').fill(body);
      await page.locator('#sendButton').click();
      await page.waitForFunction(
        count => document.querySelectorAll('#transcript .message:not(.user)').length > count,
        oldReplyCount,
        { timeout: 90000 },
      );
      const reply = (await page.locator('#transcript .message:not(.user)').last().innerText())
        .replace(/\n\d{1,2}:\d{2}.*$/, '').trim();
      const trace = await page.evaluate(async id => {
        const response = await fetch(`/operator/conversations/${encodeURIComponent(id)}`);
        if (!response.ok) throw new Error(`operator trace returned ${response.status}`);
        return response.json();
      }, conversationId);
      const order = await json(`${mockBase}/shopify/orders/${orderId}`);
      const calls = await json(`${mockBase}/_calls`);
      const delta = calls.filter(item => item.id > lastWriteId);
      const state = trace.agent_state || {};
      steps.push({
        type: 'turn', body, reply,
        conversation_status: trace.conversation?.status,
        ticket_id: trace.ticket?.id,
        trace: (trace.trace || []).map(item => ({
          node: item.node, output_summary: item.output_summary, model: item.model,
          rule_fired: item.rule_fired, branch_taken: item.branch_taken, error: item.error,
        })),
        classification: state.classification || null,
        identity: state.identity || null,
        evidence: state.evidence ? {
          resolved_order_id: state.evidence.resolved_order_id,
          tracking_status: state.evidence.tracking?.value?.status,
          fulfillment_status: state.evidence.orders?.find(f => f.value?.id === orderId)?.value?.fulfillment_status,
        } : null,
        policy_result: state.policy_result || null,
        decision: state.decision || null,
        action_result: state.action_result || null,
        order_after_turn: {
          financial_status: order.financial_status, fulfillment_status: order.fulfillment_status,
          tracking_status: order.tracking_status,
        },
        write_calls_since_start: delta.map(({ id, method, path: requestPath }) => ({ id, method, path: requestPath })),
      });
    }
    if (browserErrors.length) throw new Error(`Browser errors: ${browserErrors.join('; ')}`);
  } catch (error) {
    failure = error;
    steps.push({ type: 'harness_error', error: String(error.stack || error) });
  } finally {
    await browser.close();
  }

  const finalOrder = await json(`${mockBase}/shopify/orders/${orderId}`).catch(() => null);
  const finalCalls = await json(`${mockBase}/_calls`).catch(() => []);
  const report = {
    title: 'Picolo handover customer journey',
    started_at: startedAt.toISOString(),
    finished_at: new Date().toISOString(),
    result: failure ? 'failed' : 'completed',
    agent_mode: process.env.PICOLO_AGENT_MODE || 'read from /health',
    agent_url: base,
    mock_url: mockBase,
    customer_email: email,
    order_id: orderId,
    conversation_id: conversationId,
    initial_order: initialOrder,
    final_order: finalOrder,
    write_call_delta: finalCalls.filter(item => item.id > (steps[0]?.initial_write_call_id || 0))
      .map(({ id, method, path: requestPath }) => ({ id, method, path: requestPath })),
    browser_errors: browserErrors,
    steps,
  };
  const jsonPath = path.join(reportDir, `handover_customer_journey_${stamp}.json`);
  const mdPath = path.join(reportDir, `handover_customer_journey_${stamp}.md`);
  fs.writeFileSync(jsonPath, `${safeJson(report)}\n`, 'utf8');
  const markdown = [
    '# Picolo handover customer journey', '',
    `- Result: **${report.result.toUpperCase()}**`,
    `- Started: ${report.started_at}`, `- Finished: ${report.finished_at}`,
    `- Agent mode: ${report.agent_mode}`, `- Customer: ${email}`, `- Order: #${orderId}`,
    `- Conversation: ${conversationId || 'not created'}`, '',
    '## Transcript and per-turn evidence', '',
    ...steps.filter(step => step.type === 'turn').flatMap(step => [
      `### Customer: ${step.body}`, `**Picolo:** ${step.reply}`, '',
      `- State: ${step.conversation_status}; intents: ${(step.classification?.intents || []).join(', ') || 'unavailable'}`,
      `- Policy: ${(step.policy_result?.rule_ids || []).join(', ') || 'none'} (${step.policy_result?.resolution || 'none'})`,
      `- Action: ${step.action_result?.action_taken || 'none'}`,
      `- Nodes: ${(step.trace || []).map(node => `${node.node}=${node.output_summary || ''}`).join(' → ')}`,
      `- New mock writes: ${JSON.stringify(step.write_calls_since_start)}`, '',
    ]),
    '## Persistent state', '',
    `- Before: ${JSON.stringify(report.initial_order)}`,
    `- After: ${JSON.stringify(report.final_order)}`,
    `- Write-call delta: ${JSON.stringify(report.write_call_delta)}`,
    `- Browser errors: ${browserErrors.length ? browserErrors.join('; ') : 'none'}`,
    '',
  ].join('\n');
  fs.writeFileSync(mdPath, markdown, 'utf8');
  console.log(JSON.stringify({ result: report.result, jsonPath, mdPath, conversationId, turns: messagesCount(steps) }, null, 2));
  if (failure) process.exitCode = 1;
})().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});

function messagesCount(steps) { return steps.filter(step => step.type === 'turn').length; }
