# Agent Workspace redesign

The agent workspace at `/ui/` presents ticket entry, the seven-stage execution trace, and evidence, reply, decision, and action panels in a single responsive work area. Stage state is derived from recorded audit events; unavailable stages remain waiting or skipped instead of implying that work ran. Trace details remain inspectable.

The seeded ticket, custom JSON, analyze/reset actions, approvals, and scorecard keep their existing API integrations. The shared page navigation now links Support Inbox and Sandbox as well. Typography uses the same DM Sans/Arial stack, 14px body text, 16px section titles, and 29–34px page titles used by the support and sandbox pages.

Review images: `screenshots/agent-workspace.png` and `screenshots/agent-workspace-mobile.png`.
