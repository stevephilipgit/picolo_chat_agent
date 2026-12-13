(() => {
  'use strict';

  const $ = (selector) => document.querySelector(selector);
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  };
  const appendKV = (parent, key, value) => {
    const row = el('div', 'kv');
    row.append(el('span', 'key', key), el('span', 'value', value ?? '—'));
    parent.append(row);
  };
  const showError = (target, message) => {
    target.textContent = message;
    target.classList.remove('hidden');
  };
  const clearError = (target) => {
    target.textContent = '';
    target.classList.add('hidden');
  };
  async function request(path, options = {}) {
    const headers = new Headers(options.headers || {});
    const response = await fetch(path, { ...options, headers });
    let body;
    try { body = await response.json(); } catch { body = {}; }
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  }

  const runButton = $('#runBtn');
  const errorBanner = $('#errorBanner');
  const pipeline = $('#pipeline');
  const nodes = ['ingest', 'classify', 'identity', 'investigate', 'policy', 'decide',
    'guardrail', 'approval', 'act', 'reply', 'audit', 'error'];

  function pipelineNode(name) {
    if (name.startsWith('identity_check')) return 'identity';
    if (name.startsWith('approval') || name === 'await_approval') return 'approval';
    if (name.endsWith(':error') || name === 'pipeline:error') return 'error';
    return name;
  }

  function mergeNodeEntries(entries) {
    return entries.reduce((merged, entry) => ({
      ...merged,
      node: pipelineNode(entry.node),
      input_summary: [merged.input_summary, entry.input_summary].filter(Boolean).join(' → '),
      output_summary: [merged.output_summary, entry.output_summary].filter(Boolean).join(' → '),
      model: [...new Set([...(merged.model || '').split(',').filter(Boolean),
        ...(entry.model || '').split(',').filter(Boolean)])].join(', ') || null,
      tokens: (merged.tokens || 0) + (entry.tokens || 0),
      latency_ms: (merged.latency_ms || 0) + (entry.latency_ms || 0),
      branch_taken: entry.branch_taken || merged.branch_taken,
      rule_fired: [...new Set([...(merged.rule_fired || []), ...(entry.rule_fired || [])])],
      error: entry.error || merged.error,
    }), {});
  }

  async function loadStatus() {
    try {
      const health = await request('/health');
      $('#modeBadge').textContent = health.llm_mode || 'unknown';
      $('#healthBadge').textContent = 'API online';
    } catch (error) {
      $('#healthBadge').textContent = 'API unavailable';
      showError(errorBanner, error.message);
    }
  }

  async function loadTickets() {
    const select = $('#ticketSelect');
    try {
      const response = await request('/tickets');
      const tickets = Array.isArray(response) ? response : (response.tickets || []);
      const scenarios = Array.isArray(response) ? [] : (response.scenario_tickets || []);
      select.replaceChildren();
      select.append(el('option', '', 'Choose a seeded ticket'));
      const seededGroup = el('optgroup');
      seededGroup.label = 'Seeded tickets';
      for (const ticket of tickets) {
        const option = el('option', '', `${ticket.id} · ${ticket.subject || 'Untitled ticket'}`);
        option.value = String(ticket.id);
        seededGroup.append(option);
      }
      select.append(seededGroup);
      if (scenarios.length) {
        const scenarioGroup = el('optgroup');
        scenarioGroup.label = 'Prepared scenarios';
        for (const ticket of scenarios) {
          const option = el('option', '', `${ticket.id} · ${ticket.subject || 'Prepared scenario'}`);
          option.value = String(ticket.id);
          scenarioGroup.append(option);
        }
        select.append(scenarioGroup);
      }
      if (!tickets.length && !scenarios.length) select.append(el('option', '', 'No tickets available'));
    } catch (error) {
      select.replaceChildren(el('option', '', 'Ticket list unavailable'));
      showError(errorBanner, error.message);
    }
  }

  function setLoading(loading) {
    runButton.disabled = loading;
    runButton.replaceChildren();
    if (loading) runButton.append(el('span', 'spinner'), document.createTextNode(' Running…'));
    else runButton.textContent = 'Run analysis';
  }

  function resetRun() {
    renderPipeline([], null);
    for (const selector of ['#evidence', '#ruleHit', '#guardrail', '#decision', '#reply', '#action', '#calls']) {
      const target = $(selector);
      target.replaceChildren(el('span', 'empty', selector === '#calls' ? 'No call log loaded.' : 'No result yet.'));
    }
    $('#runMeta').textContent = '';
    clearError(errorBanner);
  }

  async function resetSandbox() {
    clearError(errorBanner);
    if (!window.confirm('Clear all local conversations, approvals, runs, mock orders and call history?')) return;
    try {
      await request('/sandbox/reset', { method: 'POST' });
      for (const key of Object.keys(localStorage)) {
        if (key === 'picolo_active_conversation' || key.startsWith('picolo_conversation_token_')) localStorage.removeItem(key);
      }
      resetRun();
      await loadTickets();
      await loadCalls();
    } catch (error) { showError(errorBanner, error.message); }
  }

  function renderPipeline(entries, result) {
    pipeline.replaceChildren();
    const audit = entries || [];
    const stages = [
      { title: 'Request understanding', nodes: ['ingest', 'classify'], hint: 'Ticket content is normalized and categorized.' },
      { title: 'Investigation', nodes: ['identity'], hint: 'Customer and order identity checks are applied.' },
      { title: 'Evidence collection', nodes: ['investigate'], hint: 'Order, tracking, and policy evidence is gathered.' },
      { title: 'Policy evaluation', nodes: ['policy'], hint: 'Relevant policy rules and reasons are recorded.' },
      { title: 'Guardrail validation', nodes: ['guardrail'], hint: 'The proposed action is checked against safety rules.' },
      { title: 'Decision and response', nodes: ['decide', 'approval', 'reply'], hint: 'The resolution and customer response are prepared.' },
      { title: 'Action execution and verification', nodes: ['act', 'audit'], hint: 'Approved actions and recorded outcomes are shown.' },
    ];
    const stageTrace = (stage, entry) => {
      const name = String(entry.node || '');
      const normalized = pipelineNode(name);
      return stage.nodes.includes(normalized)
        || (name.includes(':error') && stage.nodes.includes(name.split(':')[0]));
    };
    const globalFailures = audit.filter(entry => {
      const name = String(entry.node || '');
      return (name === 'pipeline:error' || name === 'error') && !stages.some(stage => stageTrace(stage, entry));
    });
    globalFailures.forEach(entry => pipeline.append(el('div', 'pipeline-alert', entry.error || entry.output_summary || 'The run returned a pipeline-level error.')));
    let recorded = 0;
    stages.forEach((stage, index) => {
      const entriesForStage = audit.filter(entry => stageTrace(stage, entry));
      recorded += entriesForStage.length ? 1 : 0;
      const failed = entriesForStage.some(entry => entry.error || String(entry.node).includes(':error') || entry.node === 'error');
      const blocked = stage.nodes.includes('guardrail') && result?.guardrail?.passed === false;
      const waitingApproval = stage.nodes.includes('act') && result?.run_status === 'pending';
      let status = 'waiting';
      let statusText = 'Waiting';
      if (failed) { status = 'failed'; statusText = 'Failed'; }
      else if (blocked) { status = 'blocked'; statusText = 'Blocked'; }
      else if (waitingApproval) { status = 'waiting'; statusText = 'Waiting for approval'; }
      else if (entriesForStage.length) { status = 'complete'; statusText = 'Complete'; }
      else if (result) { status = 'skipped'; statusText = 'Skipped'; }

      const card = el('article', `stage-card stage-${status}`);
      const head = el('div', 'stage-head');
      head.append(el('span', 'stage-index', String(index + 1)));
      head.append(el('span', 'stage-title', stage.title));
      head.append(el('span', `stage-status status-${status}`, statusText));
      card.append(head, el('p', 'stage-hint', stage.hint));
      if (entriesForStage.length) {
        const metrics = entriesForStage.map(entry => `${entry.node} · ${entry.latency_ms ?? '—'} ms · ${entry.tokens || 0} tokens`).join(' / ');
        card.append(el('p', 'stage-metrics', metrics));
        const details = el('details', 'stage-details');
        details.append(el('summary', '', 'Inspect stage trace'));
        entriesForStage.forEach(entry => {
          const trace = el('div', 'stage-trace');
          trace.append(el('strong', '', entry.node));
          for (const [label, value] of [['Input', entry.input_summary], ['Output', entry.output_summary],
            ['Branch', entry.branch_taken], ['Rules', Array.isArray(entry.rule_fired) ? entry.rule_fired.join(', ') : entry.rule_fired],
            ['Failure', entry.error]]) {
            if (value) trace.append(el('p', '', `${label}: ${value}`));
          }
          details.append(trace);
        });
        card.append(details);
      } else if (waitingApproval) {
        card.append(el('p', 'stage-note', 'This action stays paused until an approval is recorded.'));
      } else if (status === 'skipped') {
        card.append(el('p', 'stage-note', 'No audit entry was returned for this stage.'));
      }
      pipeline.append(card);
    });
    $('#pipelineCount').textContent = result
      ? `${recorded} of ${stages.length} stages recorded · ${result.run_status || 'processed'}`
      : 'Waiting for a run';
  }

  function renderState(state) {
    const ticket = state.ticket || {};
    const raw = ticket.raw || {};
    const evidence = state.evidence || {};
    const evidenceBox = $('#evidence');
    evidenceBox.replaceChildren();
    appendKV(evidenceBox, 'Ticket', `${raw.id ?? '—'} · ${ticket.normalized?.subject || raw.subject || 'Untitled'}`);
    appendKV(evidenceBox, 'Customer', raw.email || ticket.normalized?.email || '—');
    appendKV(evidenceBox, 'Workflow stage', state.run_status || 'processed');
    appendKV(evidenceBox, 'Identity check', state.identity?.verified === null || state.identity?.verified === undefined
      ? 'not recorded' : state.identity.verified ? 'verified' : `mismatch: ${state.identity.reason || 'details did not match'}`);
    appendKV(evidenceBox, 'Applicable policy', (state.evidence?.policy_chunks || []).map(item => `${item.rule_id} (${item.source}): ${item.text}`).join('\n') || 'No policy excerpt recorded');
    const messages = raw.messages || [];
    appendKV(evidenceBox, 'Messages', messages.map(item => `${item.from || 'unknown'}: ${item.body || ''}`).join('\n') || 'No ticket messages');
    appendKV(evidenceBox, 'Orders', JSON.stringify(evidence.orders || []));
    appendKV(evidenceBox, 'Tracking', JSON.stringify(evidence.tracking || null));

    const rules = state.policy_result?.rule_ids || state.decision?.policy_rules || [];
    const ruleBox = $('#ruleHit');
    ruleBox.replaceChildren();
    if (!rules.length) ruleBox.append(el('span', 'empty', 'No policy rule recorded.'));
    rules.forEach(rule => ruleBox.append(el('span', 'tag', rule)));
    (state.policy_result?.reasons || []).forEach(reason => ruleBox.append(el('div', 'value', reason)));

    const guard = state.guardrail || {};
    const guardBox = $('#guardrail');
    guardBox.replaceChildren();
    appendKV(guardBox, 'Passed', guard.passed === undefined ? '—' : String(guard.passed));
    appendKV(guardBox, 'Approval required', String(guard.approval_required || false));
    appendKV(guardBox, 'Reason', guard.blocked_reason || '—');
    appendKV(guardBox, 'Idempotency key', guard.idempotency_key || '—');

    const decisionBox = $('#decision');
    decisionBox.replaceChildren();
    appendKV(decisionBox, 'Resolution', state.decision?.resolution || '—');
    appendKV(decisionBox, 'Approval status', state.approval?.status || (state.run_status === 'pending' ? 'pending' : 'not required'));
    appendKV(decisionBox, 'Confidence', state.decision?.confidence ?? '—');
    appendKV(decisionBox, 'Rationale', state.decision?.rationale || '—');
    appendKV(decisionBox, 'Proposed action', state.decision?.recommended_action || state.decision?.resolution || '—');

    const replyBox = $('#reply');
    replyBox.replaceChildren();
    appendKV(replyBox, 'Draft', state.reply?.draft || '—');
    appendKV(replyBox, 'Linter', state.reply?.linter_passed === null || state.reply?.linter_passed === undefined
      ? 'not run' : state.reply.linter_passed ? 'PASS' : 'FAIL');
    appendKV(replyBox, 'Linter issues', (state.reply?.linter_issues || []).join('; ') || '—');

    const actionBox = $('#action');
    actionBox.replaceChildren();
    appendKV(actionBox, 'Action', state.action_result?.action_taken || 'No action');
    appendKV(actionBox, 'Response', JSON.stringify(state.action_result?.api_response || null));
    appendKV(actionBox, 'Reply delivery', JSON.stringify(state.action_result?.reply_api_response || null));
    if (state.errors?.length) showError(errorBanner, state.errors.join(' · '));
  }

  async function loadCalls() {
    const box = $('#calls');
    box.replaceChildren();
    const calls = await request('/mock/calls');
    if (!calls.length) { box.append(el('span', 'empty', 'No mock writes recorded.')); return; }
    for (const call of calls) {
      const row = el('div', 'call');
      row.append(el('strong', '', `${call.method} ${call.path}`));
      row.append(document.createTextNode(` · key=${call.idempotency_key || 'none'} · ${call.timestamp}\n${JSON.stringify(call.body)}`));
      box.append(row);
    }
  }

  async function runTicket() {
    clearError(errorBanner);
    let payload;
    const customText = $('#customTicket').value.trim();
    if (customText) {
      try { payload = JSON.parse(customText); }
      catch { showError(errorBanner, 'Custom ticket must be valid JSON.'); return; }
      if (!payload || !Number.isInteger(Number(payload.id))) {
        showError(errorBanner, 'Custom ticket JSON needs an integer id.'); return;
      }
      payload.id = Number(payload.id);
    } else if ($('#ticketSelect').value) {
      payload = { id: Number($('#ticketSelect').value) };
    } else {
      showError(errorBanner, 'Choose a seeded ticket or enter a custom ticket.'); return;
    }
    resetRun();
    setLoading(true);
    $('#runMeta').append(el('span', 'spinner'), document.createTextNode(' Processing ticket…'));
    const started = performance.now();
    try {
      const state = await request('/tickets/process', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      renderState(state);
      renderPipeline(state.audit, state);
      $('#runMeta').replaceChildren(el('span', `tag state-${state.run_status || 'completed'}`, state.run_status || 'completed'), document.createTextNode(` ${Math.round(performance.now() - started)} ms total`));
      await loadCalls();
    } catch (error) {
      showError(errorBanner, error.message);
      $('#runMeta').textContent = 'Run failed';
      pipeline.replaceChildren(el('div', 'empty', 'No pipeline result was returned.'));
    } finally { setLoading(false); }
  }

  async function loadApprovals() {
    const list = $('#approvalList');
    list.replaceChildren();
    try {
      const approvals = await request('/approvals');
      $('#approvalCount').textContent = approvals.length ? `(${approvals.length})` : '';
      if (!approvals.length) { list.append(el('span', 'empty', 'No pending approvals.')); return; }
      approvals.forEach(approval => {
        const card = el('article', 'approval');
        card.append(el('strong', '', `Ticket ${approval.ticket_id} · ${approval.resolution}`));
        card.append(el('p', '', approval.summary));
        card.append(el('p', '', approval.recommended_action));
        const actions = el('div', 'approval-actions');
        for (const action of ['approve', 'reject']) {
          const button = el('button', `btn ${action === 'reject' ? 'danger' : ''}`, action[0].toUpperCase() + action.slice(1));
          button.addEventListener('click', async () => {
            clearError($('#approvalError'));
            button.disabled = true;
            try {
              const outcome = await request(`/approvals/${encodeURIComponent(approval.approval_id)}/${action}`, { method: 'POST' });
              if (outcome.run) {
                renderState(outcome.run);
                renderPipeline(outcome.run.audit, outcome.run);
                await loadCalls();
              }
              await loadApprovals();
            } catch (error) { showError($('#approvalError'), error.message); button.disabled = false; }
          });
          actions.append(button);
        }
        card.append(actions);
        list.append(card);
      });
    } catch (error) { showError($('#approvalError'), error.message); }
  }

  function renderScorecard(data) {
    const container = $('#scorecardContent');
    container.replaceChildren();
    if (!data || typeof data !== 'object') { container.append(el('span', 'empty', 'Scorecard response is empty.')); return; }
    const summary = el('div');
    const total = data.total_scenarios ?? data.total ?? '—';
    summary.append(el('div', 'value', `Mode: ${data.mode || 'unknown'} · Run date: ${data.run_date || 'unknown'}`));
    if (data.mode === 'fake') summary.append(el('div', 'tag', 'FakeLLM: plumbing check only'));
    summary.append(el('div', 'score-big', `${data.resolution_accuracy ?? '—'}`));
    summary.append(el('div', '', `Resolution accuracy · ${data.completed_scenarios ?? total} completed / ${data.failed_scenarios ?? 0} failed · ${total} scenarios`));
    container.append(summary);
    const table = el('table', 'table');
    const header = el('tr');
    ['Metric', 'Value'].forEach(text => header.append(el('th', '', text)));
    table.append(header);
    for (const [key, value] of Object.entries(data)) {
      if (key === 'details' || typeof value === 'object') continue;
      const row = el('tr'); row.append(el('td', '', key), el('td', '', value)); table.append(row);
    }
    container.append(table);
  }

  async function loadScorecard() {
    clearError($('#scorecardError'));
    try { renderScorecard(await request('/evals/scorecard')); }
    catch (error) { $('#scorecardContent').replaceChildren(); showError($('#scorecardError'), error.message); }
  }

  document.querySelectorAll('.nav button').forEach(button => button.addEventListener('click', () => {
    document.querySelectorAll('.nav button').forEach(item => item.classList.toggle('active', item === button));
    for (const [page, selector] of [['run', '#runPage'], ['approvals', '#approvalsPage'], ['scorecard', '#scorecardPage']]) {
      $(selector).classList.toggle('hidden', page !== button.dataset.page);
    }
    if (button.dataset.page === 'approvals') loadApprovals();
    if (button.dataset.page === 'scorecard') loadScorecard();
  }));
  runButton.addEventListener('click', runTicket);
  $('#resetBtn').addEventListener('click', resetSandbox);
  $('#refreshApprovals').addEventListener('click', loadApprovals);
  $('#refreshScorecard').addEventListener('click', loadScorecard);
  renderPipeline([], null);
  loadStatus();
  loadTickets();
})();
