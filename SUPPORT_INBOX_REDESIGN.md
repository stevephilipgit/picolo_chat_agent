# Support Inbox redesign

The support console at `/operator` uses a three-column workbench: conversation search and filters, the selected transcript and reply actions, and customer/order context. The escalation queue remains available from the inbox, while order administration lives on `/sandbox`.

The header places connection state with the support controls. Reset and refresh controls use labeled icon buttons. Conversation selection, ownership, customer replies, approvals, escalation review, and manual queue refresh continue to use the existing operator API routes. Automatic polling was removed so the active inbox does not unexpectedly refresh while an agent is working.

At narrow widths the columns stack, with transcript, context, and queue tables retaining their own scroll behavior. Body text, empty-state text, and headings share the DM Sans/Arial fallback stack and consistent 14px body, 20px section, and 29–34px page title scale.

Review images: `screenshots/support-inbox.png` and `screenshots/support-inbox-mobile.png`.
