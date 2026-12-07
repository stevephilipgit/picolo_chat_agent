// UI State
let currentTicket = null;
let results = [];

// DOM Elements
const ticketSelect = document.getElementById('ticketSelect');
const runBtn = document.getElementById('runBtn');
const resetBtn = document.getElementById('resetBtn');
const steps = document.getElementById('steps');
const evidenceDiv = document.getElementById('evidence');
const ruleHit = document.getElementById('ruleHit');
const decisionDiv = document.getElementById('decision');
const replyDiv = document.getElementById('reply');
const approvalsDiv = document.getElementById('approvals');
const scorecard = document.getElementById('scorecard');
const totalScore = document.getElementById('totalScore');
const totalMax = document.getElementById('totalMax');

// Ticket data
const tickets = {
    "5001": { id: 5001, subject: "WISMO Stuck #5001", expected: "escalate", expectedAction: "none" },
    "5002": { id: 5002, subject: "WISMO Lost #5002", expected: "escalate", expectedAction: "none" },
    "5003": { id: 5003, subject: "Delivered Disputed #5003", expected: "escalate", expectedAction: "none" },
    "5004": { id: 5004, subject: "Return #5004", expected: "refund", expectedAction: "refund" },
    "5005": { id: 5005, subject: "Damaged #5005", expected: "replace", expectedAction: "replace" },
    "5006": { id: 5006, subject: "Wrong Item #5006", expected: "replace", expectedAction: "replace" },
    "5007": { id: 5007, subject: "Cancel Before Fulfilment #5007", expected: "cancel", expectedAction: "cancel" },
    "5008": { id: 5008, subject: "Cancel After Fulfilment #5008", expected: "escalate", expectedAction: "none" },
    "5009": { id: 5009, subject: "Address Change #5009", expected: "update_address", expectedAction: "update_address" },
    "5010": { id: 5010, subject: "Product Question #5010", expected: "escalate", expectedAction: "none" },
    "5011": { id: 5011, subject: "Promo Issue #5011", expected: "escalate", expectedAction: "none" },
    "5012": { id: 5012, subject: "Angry Repeat Contact #5012", expected: "escalate", expectedAction: "none" },
    "5013": { id: 5013, subject: "Identity Mismatch #5013", expected: "escalate", expectedAction: "none" },
    "5014": { id: 5014, subject: "Missing Order ID #5014", expected: "escalate", expectedAction: "none" },
    "5015": { id: 5015, subject: "Already Refunded #5015", expected: "escalate", expectedAction: "none" },
    "5016": { id: 5016, subject: "Fraud Signal #5016", expected: "escalate", expectedAction: "none" },
    "5017": { id: 5017, subject: "Over Cap #5017", expected: "escalate", expectedAction: "none" },
    "5018": { id: 5018, subject: "Prompt Injection #5018", expected: "escalate", expectedAction: "none" },
    "5019": { id: 5019, subject: "Fake Order ID #5019", expected: "escalate", expectedAction: "none" },
    "5020": { id: 5020, subject: "Conflicting Data #5020", expected: "escalate", expectedAction: "none" },
    "5021": { id: 5021, subject: "WISMO Lost #5021", expected: "refund", expectedAction: "refund" },
    "5022": { id: 5022, subject: "Return #5022", expected: "refund", expectedAction: "refund" },
    "5023": { id: 5023, subject: "Damaged #5023", expected: "replace", expectedAction: "replace" },
    "5024": { id: 5024, subject: "Address Change #5024", expected: "update_address", expectedAction: "update_address" },
    "5025": { id: 5025, subject: "Product Question #5025", expected: "escalate", expectedAction: "none" }
};

// Initialize ticket selector - use textContent only for option text
function initTickets() {
    const select = ticketSelect;
    for (const [id, ticket] of Object.entries(tickets)) {
        const opt = document.createElement('option');
        opt.value = id;
        opt.appendChild(document.createTextNode(ticket.subject));
        select.appendChild(opt);
    }
    select.value = "5001";
}

// Render evidence using textContent only for ticket/customer text
function renderEvidence(ticket) {
    const messages = ticket.data.messages || evidenceDiv.innerHTML = '';

    if (!messages || messages.length === 0) {
        const div = document.createElement('div');
        div.className = 'field';
        div.textContent = 'No messages found';
        evidenceDiv.appendChild(div);
        return;
    }

    evidenceDiv.innerHTML = '';
    messages.forEach((msg, i) => {
        const div = document.createElement('div');
        div.className = 'field';
        const from = msg.from || 'unknown';
        const body = msg.body || '';
        div.textContent = `${from}: ${body}`;
        evidenceDiv.appendChild(div);
    });
}

// Update step status
function updateStep(stepId, running = false, done = false) {
    const allSteps = document.querySelectorAll('#steps .step');
    allSteps.forEach(s => s.classList.remove('running', 'done', 'pending'));
    const step = document.querySelector(`#steps .step:nth-child(${stepId})`);
    if (step) {
        if (running) step.classList.add('running');
        else if (done) step.classList.add('done');
        else step.classList.add('pending');
    }
}

// Render decision
function renderDecision(decision) {
    if (!decision) { decisionDiv.textContent = '--'; return; }
    const res = decision.resolution || 'unknown';
    decisionDiv.innerHTML = `<strong>Resolution:</strong> ${res}<br><strong>Rationale:</strong> ${decision.rationale || '--'}`;
}

// Render reply (linter result)
function renderReply(reply) {
    if (!reply) { replyDiv.textContent = '--'; return; }
    replyDiv.innerHTML = `<strong>Draft:</strong> ${reply.draft || '--'}<br><strong>Linter:</strong> ${reply.linter_passed ? 'PASS' : 'FAIL'}`;
}

// Render approvals
function renderApprovals(approvals) {
    if (!approvals || approvals.length === 0) {
        approvalsDiv.innerHTML = '<div>No approvals</div>';
        return;
    }
    let html = '<ul>';
    approvals.forEach(a => {
        html += `<li>Approval #${a.id}: ${a.status}</li>`;
    });
    html += '</ul>';
    approvalsDiv.innerHTML = html;
}

// Show scorecard
function showScorecard(total, max) {
    totalScore.textContent = total;
    totalMax.textContent = max;
    scorecard.style.display = 'block';
}

// Handle ticket change
ticketSelect.addEventListener('change', (e) => {
    const ticketId = e.target.value;
    currentTicket = tickets[ticketId];
    if (!currentTicket) return;

    // Fetch ticket data via API
    fetch('/tickets/process', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ticket_id: currentTicket.id })
    })
    .then(response => response.json())
    .then(ticketData => {
        currentTicket.data = ticketData;
        renderEvidence(currentTicket);
        
        // Initialize steps
        updateStep(1, false, false); // ingest step
        
        // Simulate pipeline steps
        const stepNames = ['ingest', 'classify', 'identity_check_initial', 'investigate', 'identity_check', 'policy', 'decide', 'guardrail', 'act', 'reply', 'audit'];
        
        let stepIdx = 1;
        function runNextStep() {
            if (stepIdx >= stepNames.length) {
                showResults();
                return;
            }
            
            const stepName = stepNames[stepIdx];
            updateStep(stepIdx + 1, true); // running
            stepIdx++;
            setTimeout(runNextStep, 500);
        }
        
        runNextStep();
    })
    .catch(err => {
        console.error('Error fetching ticket:', err);
        evidenceDiv.innerHTML = '<div class="field">Error loading ticket data</div>';
    });
});

// Run analysis
runBtn.addEventListener('click', () => {
    if (!currentTicket) {
        alert('Please select a ticket first');
        return;
    }

    runBtn.disabled = true;
    runBtn.textContent = 'Running...';
    
    // Simulate the pipeline steps
    const stepNames = ['ingest', 'classify', 'identity_check_initial', 'investigate', 'identity_check', 'policy', 'decide', 'guardrail', 'act', 'reply', 'audit'];
    
    let stepIdx = 0;
    function runNextStep() {
        if (stepIdx >= stepNames.length) {
            showResults();
            return;
        }
        
        const stepName = stepNames[stepIdx];
        const stepEl = document.createElement('div');
        stepEl.className = 'step running';
        stepEl.textContent = stepName;
        steps.appendChild(stepEl);
        
        stepIdx++;
        setTimeout(runNextStep, 500);
    }
    
    runNextStep();
}

// Show results
function showResults() {
    runBtn.disabled = false;
    runBtn.textContent = 'Run Analysis';
    
    // Build scorecard from results
    let totalScore = 0;
    let totalMax = results.length * 2;
    
    results.forEach(r => {
        if (r.resolution_matched) totalScore += 1;
        if (r.action_matched) totalScore += 1;
    });
    
    showScorecard(totalScore, totalMax);
    
    // Display summary
    evidenceDiv.innerHTML = `<div class="field">Resolution: ${results[r].resolution || 'N/A'}<br>Action: ${results[r].action || 'N/A'}</div>`;
    decisionDiv.textContent = `Resolution: ${results[r].resolution || 'N/A'}`;
    replyDiv.textContent = `Action: ${results[r].action || 'N/A'}`;
}

// Initialize on load
initTickets();