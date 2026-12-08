# MCP tools

Merged into the README section "MCP tools and agent API" on 2026-12-07 (TRACK03 Step 5). The README is now the source; this copy is kept for history.

## Using the MCP server

```
python -m app.mcp_server           # stdio, for local clients
python -m app.mcp_server --http    # streamable HTTP on :8765/mcp, bearer MCP_AUTH_TOKEN
```

Every call acts as `MCP_USER_EMAIL`. With `AUTH_REQUIRED=true` a tool only reaches projects that user belongs to, and a
viewer cannot use the one write tool. Every tool returns the standard agent envelope (status, summary, result,
confidence, sources). A tool for an agent the administrator switched off returns status `disabled`.

| Tool | What it does | Changes data |
|---|---|---|
| `list_packages` | Packages with status and deadlines | no |
| `list_bids` | Bids received and vendors not yet submitted (sealed bids show only who and when) | no |
| `create_bid_invites` | Drafts invites. With `confirm=false` (default) nothing is created and nothing is sent. With `confirm=true` the invites are created but never emailed; sending is done from the package page | only with `confirm=true` |
| `assess_vendor` | A2 trust checks for a bidder, with each check's source and any NOT_CHECKED reason | runs checks |
| `level_bids` | A3 leveled comparison and recommendation (the award stays a human decision) | runs agent |
| `check_submittal` | A4 requirement-by-requirement verdicts from the rules engine | runs agent |
| `predict_lead_time` | A5 P10/P50/P90 weeks with the method used | runs agent |
| `get_watch_events` / `get_route_alerts` | A6 events with source URLs and times | no |
| `assess_delivery_risk` | A7 chance of missing the need-by date; optional `what_if` overrides run as pure computation | no |
| `find_alternatives` | A8: only products from the datasheet library, with days saved when the project network is known | runs agent |
| `latest_safe_po_date` | A7: the last date a PO can be placed and still arrive on time (P80) | no |
| `get_item_passport` | Ordered passport events for an item | no |
| `explain_decision` | Who decided, on which inputs (hash), versions, and whether the facts changed since (STALE). Approving or awarding is never possible over MCP | no |
| `ask_why` | Verified answer with citations, or an abstention | no |

### Document tools

Documents are uploaded in the app (or `POST /api/v1/projects/{id}/files`); MCP tools refer to them by id:

- `check_submittal(project_id, spec_document_id, submittal_document_id, item_code)` compares a stored submittal with its spec.
- Scanned pages read at low confidence are reported on the document (`meta.ocr_low_confidence_pages`) and in the upload response.
- Attachments of a type that is not read automatically (for example a DOCX or an image) are kept and returned as `warnings`; nothing is ignored silently.

### Honest by design

- No tool awards, approves, sends an email or places an order.
- `create_bid_invites` says plainly whether anything was created (`created`) and that nothing was sent (`sent: false`).
