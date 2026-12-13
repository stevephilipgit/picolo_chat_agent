const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const base = process.env.PICOLO_BASE_URL || 'http://127.0.0.1:18081';
const executablePath = process.env.PLAYWRIGHT_BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const screenshotDir = process.env.PICOLO_SCREENSHOT_DIR;
if (screenshotDir) fs.mkdirSync(screenshotDir, { recursive: true });

(async () => {
  const browser = await chromium.launch({ headless: true, executablePath, args: ['--no-sandbox'] });
  const context = await browser.newContext();
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(`pageerror: ${error.message}`));
  page.on('response', response => {
    if (response.status() >= 400 && !response.url().endsWith('/favicon.ico')) {
      errors.push(`${response.status()} ${response.url()}`);
    }
  });

  try {
    for (const route of ['/', '/operator', '/ui/']) {
      const response = await page.goto(`${base}${route}`, { waitUntil: 'domcontentloaded' });
      assert.equal(response.status(), 200, `${route} should load`);
      assert.doesNotMatch(await page.locator('body').innerText(), /^Not Found$/m, `${route} rendered Not Found`);
    }

    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await page.locator('.add-to-bag').first().waitFor();
    if (screenshotDir) await page.screenshot({ path: path.join(screenshotDir, 'storefront.png'), fullPage: true });
    await page.locator('.add-to-bag').first().click();
    assert.equal(await page.locator('#bagCount').innerText(), '1', 'guest cart counter should increment');
    await page.locator('#bagButton').click();
    assert.equal(await page.locator('#checkoutAuthPrompt').isVisible(), true, 'guest checkout should request an account');
    assert.equal(await page.locator('#placeOrder').isVisible(), false, 'guest cannot place an order');
    await page.locator('#checkoutSignIn').click();
    await page.locator('#accountRegisterForm [name="name"]').fill('Playwright Buyer');
    await page.locator('#accountRegisterForm [name="email"]').fill(`pw-${Date.now()}@example.com`);
    await page.locator('#accountRegisterForm [name="password"]').fill('browser-test-password-8');
    await page.locator('#accountRegisterForm button[type="submit"]').click();
    await page.locator('#checkoutAuthPrompt').waitFor({ state: 'hidden' });
    await page.locator('#checkoutAuthPrompt').waitFor({ state: 'hidden' });
    assert.equal(await page.locator('#placeOrder').isVisible(), true, 'sign-in unlocks checkout');
    await page.locator('#placeOrder').click();
    await page.locator('#checkoutResult:not(.hidden)').waitFor();
    const orderId = (await page.locator('#placedOrderTitle').innerText()).match(/#(\d+)/)?.[1];
    assert.ok(orderId, 'checkout should show the created order ID');
    await page.locator('#authPanel').evaluate(element => element.classList.remove('hidden'));
    await page.locator('.account-orders-table').waitFor();
    assert.match(await page.locator('.account-orders-table').innerText(), new RegExp(`#${orderId}`));

    await page.goto(`${base}/operator`, { waitUntil: 'domcontentloaded' });
    const status = page.locator(`#orderRows select[aria-label="Status for order ${orderId}"]`);
    await status.waitFor();
    await status.selectOption('shipped');
    await status.locator('xpath=ancestor::form').locator('button[type="submit"]').click();
    await page.locator(`#orderRows tr:has(select[aria-label="Status for order ${orderId}"]) .pill`).filter({ hasText: 'shipped' }).waitFor();

    await page.goto(`${base}/`, { waitUntil: 'domcontentloaded' });
    await page.locator('#accountButton').click();
    await page.locator('.account-orders-table').waitFor();
    assert.match(await page.locator('.account-orders-table').innerText(), /shipped/i, 'customer table reflects agent status');
    if (screenshotDir) await page.screenshot({ path: path.join(screenshotDir, 'customer-orders.png'), fullPage: true });
    await page.getByRole('button', { name: 'Ask Picolo', exact: true }).first().click();
    await page.locator('#chatInput').fill('Where is my order now?');
    await page.locator('#sendButton').click();
    await page.locator('#transcript .message:not(.user)').first().waitFor({ timeout: 60000 });
    const assistantReply = await page.locator('#transcript .message:not(.user)').first().innerText();
    assert.ok(assistantReply.trim().length > 10, 'agent should return a useful response');
    assert.match(assistantReply, /shipped/i, 'agent should use the current order status');
    assert.doesNotMatch(assistantReply, /not found|agent request failed/i);
    await page.goto(`${base}/operator`, { waitUntil: 'domcontentloaded' });
    const thread = page.locator('#conversationList .conversation-row').filter({ hasText: /pw-\d+@example\.com/ }).first();
    await thread.waitFor(); await thread.click();
    await page.locator('#detail:not(.hidden)').waitFor();
    await page.locator('#executionTrace .trace-row').first().waitFor();
    if (screenshotDir) await page.screenshot({ path: path.join(screenshotDir, 'agent-conversation.png'), fullPage: true });
    assert.match(await page.locator('#detailMessages').innerText(), /Where is my order now\?/i);
    assert.match(await page.locator('#customerContext').innerText(), new RegExp(`#${orderId}`));
    assert.deepEqual(errors, [], `unexpected browser errors: ${errors.join('; ')}`);
    console.log(JSON.stringify({ routes: ['/', '/operator', '/ui/'], orderId, customerStatus: 'shipped', assistantReply }, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error.stack || error);
  process.exitCode = 1;
});
