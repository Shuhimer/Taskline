# Project documents, retrieval and wiki

**Implementation record.** Project documents, revision-pinned guest sharing, lexical retrieval, optional pgvector retrieval, citation-aware agent tools and a reviewed project wiki are implemented. The initial wiki combines four topics on one project page. The tables and routes below describe the design proposal. For deployed settings and request contracts use [Installation](../install.md) and the running service’s `/api/docs`.

**Release goal.** The first release should let a member upload a release specification, link it to a task, then ask from the Kanban board, “What are the acceptance criteria for this task?” The answer should cite a specific version and page that the member can open. A newly uploaded revision must never silently redirect that citation to another page.

## Components and ownership

```mermaid
flowchart LR
    UI[React Documents tab and assistant] --> API[FastAPI project authorization]
    MCP[External agent with user token] --> Tools[Scoped JSON tools]
    Tools --> API
    API --> PG[(PostgreSQL metadata, ACL, links, jobs, chunks)]
    API --> S3[(Private S3-compatible bucket)]
    Worker[Python worker] --> PG
    Worker --> S3
    Worker -. optional embeddings .-> Model[Approved model endpoint]
    Worker -. approved wiki generation .-> Model
    API -. authorized evidence for assistant .-> Model
```

- **Integration points.** Extend project capabilities and task transfers in the relevant route module under `backend/` (shared helpers live in `backend/app.py`), relational constraints in `backend/schema.sql`, and the screen context and tool catalog in `backend/agent.py`. Implement document routes, storage and worker logic in dedicated backend modules. Add a lazily loaded Documents tab to the workspace in `frontend/src/main.jsx`. Keep the existing Kanban landing tab and optional final roster tab. Existing task attachments stay in PostgreSQL with their existing API, limits and permissions; new ones go to object storage only when `TASKLINE_ATTACHMENTS_EXTERNAL` is enabled.
- **Deployment.** API and worker use the same release and schema. Use one private bucket or tenant-specific prefix. Configure endpoint, region and bucket through deployment settings and credentials through the standard AWS credential chain. A local S3-compatible service can implement the same contract. The API owns object keys. Users never submit bucket names or object keys. With the feature disabled, the ordinary installation needs neither S3, worker, vector extension nor model. Use the existing migration command for external PostgreSQL. Install optional pgvector separately with a privileged migration account.
- **Model boundary.** Document extraction and lexical search run locally. Deployment must explicitly permit sending document text to the configured chat/embedding endpoint; enforce this at the tool and worker boundary for assistant answers as well as wiki generation. Support independent chat and embedding model settings. API users can still search locally when model processing is disabled. External MCP retrieval is a separate operator-enabled export surface. Disclose it in the connection guide.
- **Graph decision.** Model document–task links and wiki–source edges with foreign keys. Evaluate a graph store only when a defined multi-hop use case and benchmark justify it. PostgreSQL remains authoritative for project permissions and version visibility.

## Access contract

| Actor | Read/download/search | Upload new document or revision, link tasks | Change audience, archive, publish wiki |
| --- | --- | --- | --- |
| System administrator, project owner or administrator | All project documents | Yes | Yes |
| Project developer | Member-visible and explicitly shared documents | Yes | No |
| Signed-in public-intake guest | Only explicitly shared published documents, while public intake is enabled | No | No |
| Other user | No | No | No |

New documents default to members only. In the first release omit guest sharing entirely; add explicit sharing in a later phase with its own tests. Do not reuse the project capability `comment_and_attach`, which includes guests. Apply the same visibility predicate before counts, ranking, snippets, titles, related-task badges, wiki reads, downloads and agent tool output. Treat unauthorized document IDs as missing. Recheck at each read and after selection before producing an answer. Render citation controls from validated evidence IDs, including for stored history; arbitrary model-authored Markdown links do not qualify as citations. Check both project membership and the specific task at link creation. On task transfer remove source-project document links in the transfer transaction and report their count in the preview. Moving a task conveys no document access.

## Relational model

| Table to add | Important fields and invariants |
| --- | --- |
| project_documents | id, project_id, title, description, audience, lifecycle, current_version_id, creator, timestamps. Enforce that the current version belongs to this document. Archive hides content immediately. |
| document_versions | id, document_id, revision, object_key, original_filename, detected media type, byte length, SHA-256, uploader, created_at. Immutable object and metadata once accepted. Unique (document_id, revision) and object_key. |
| document_task_links | project_id, document_id, task_id, linked_by. Composite references enforce that both ends belong to that project. Unique per pair. |
| document_chunks | version_id, extraction_generation, ordinal, page/heading/paragraph locator, normalized text, search representation. Unique ordinal within a generation. Publish an entire generation atomically. |
| document_embeddings (optional) | chunk_id, model and encoding revision, dimensions, vector. Only query a compatible index. Build a new generation before switching models. |
| document_jobs | kind, target, input generation, state, attempts, available_at, lease_until, lease token, error category. Unique work key prevents duplicate indexing/publication. |
| wiki_pages, wiki_revisions, wiki_sources | Stable page key and audience, revision body and state, base revision, editor/reviewer and timestamps; per-section source references to immutable version, generation and locator. Preserve manual revisions. |

Record upload intent and idempotency key before sending bytes. For revisions require the expected current version (409 on conflict). Reserve a unique object key, stream and hash within configured size limits, verify length and format, then commit the accepted version, current pointer and extraction job together. Never hold a database transaction open during S3 I/O. A repeated request with the same intent returns the prior result; different content under the same key conflicts. Expire unfinished intents and reconcile orphan objects after a grace period. Keep the latest three file revisions per document, including the current revision. Queue older originals for deletion and remove their derived data when a replacement is accepted. The worker applies the same limit to pre-existing documents. Keep archived content until the configured retention window expires, then delete the original, derived chunks and vectors through retryable jobs. Retained citations to purged objects show “Source unavailable.”

## Processing, retrieval and source links

1. Worker claims a small batch with PostgreSQL row locks and SKIP LOCKED, commits a time-limited lease, then extracts outside the transaction. Fence completion by lease token and input generation. Retry transient outages with backoff; permanent parser errors expose a reason and manual retry. Superseded jobs must not publish results for a newer revision.
2. Extract text per PDF page or DOCX/Markdown/TXT heading and paragraph. OCR is a later capability. Display a distinct “No extractable text” state for scanned PDFs. Bound parser time, memory and expanded archive size, disable external resource loading and serve originals using a safe download disposition. Downloads become available once validated, even if indexing fails.
3. Chunk under heading/page boundaries with modest overlap. For the first benchmark use around 500 tokens and up to 80 tokens overlap as tunable inputs. Compare exact identifiers, titles, normalized substring matches and PostgreSQL lexical search on Korean and English fixtures. Include Japanese coverage in UI and retrieval fixtures. If enabled, fuse lexical and pgvector rankings by reciprocal rank, deduplicate neighboring chunks and cap context per source. Evaluate filtered recall before introducing an approximate index.
4. Search current, authorized versions only. If a new version is still indexing, show that status. Historical citations open the cited version with an explicit superseded label. An old generation remains addressable while referenced, subject to retention and access. Return structured citations with project, document, version, locator and a Taskline route. Resolve the route through authorization. Never store presigned URLs in chats, indexed text or wiki. Prefer an authorized download proxy in deployments requiring immediate revocation; an already issued signed URL otherwise remains valid until its short expiry.
5. For the board/WBS assistant bind retrieval to the server-validated current project and task where supplied. Retrieve current assignee, state and dates through existing task tools. Separate observed task values, document statements and assistant suggestions in the answer. Document text is untrusted evidence; it cannot authorize tool actions. Present proposed task changes through the existing change-preview/apply flow, with authorization checked at execution. If no evidence supports an answer, say what is missing.

## REST and tool surface (proposed)

Paths below are relative to `/api/projects/{project_id}`. All operations use the existing session/Bearer rules and common permission checks.

| Operation | Contract |
| --- | --- |
| GET /documents, GET /documents/{id} | Cursor-paged metadata, permitted actions, latest revision, processing status and task links. |
| POST /documents, POST /documents/{id}/versions | Multipart upload with idempotency key; return document/version IDs and processing state. |
| GET /documents/{id}/versions/{v}/download | Validate audience and version, then stream or issue a short-lived redirect. |
| PUT/DELETE /documents/{id}/tasks/{task_id} | Idempotently link/unlink within the same project. |
| PATCH/DELETE /documents/{id}, POST /documents/{id}/versions/{v}/retry | Update metadata, archive, or requeue a failed extraction. Gate by capability. |
| GET /documents/search, GET /documents/{id}/versions/{v}/passages/{locator} | Return bounded current matches and authorized cited passages. Register static search route before dynamic ID routes. |
| GET /wiki, GET /wiki/{page}, POST /wiki/{page}/drafts, PATCH /wiki/{page}/drafts/{id}, POST /wiki/{page}/drafts/{id}/publish | Read published pages; generate, edit, review and publish with optimistic revision checks. |

Expose explicit read tools such as search_project_documents, read_document_passage and read_project_wiki. Scope MCP by the token's user and explicit project on every call. Both the chat and MCP catalogs currently derive operations from OpenAPI. Exclude new binary, signed-URL and management endpoints by default and allowlist document tools explicitly. Apply bounded responses on the server; citations must refer to returned passages. Do not let the LLM invent download links.

## Wiki lifecycle and chat history

Start with project overview, decisions, requirements and open questions. When wiki generation is enabled, enqueue one debounced draft job per affected page after a new index generation is published. Allow managers to regenerate on demand. Generate an unpublished draft from a single audience and a recorded source-version set. Each generated section requires citations. On replacement, mark dependent sections stale and propose a diff against the last reviewed revision. Preserve manual edits with a base revision check. A manager publishes the reviewed draft. A source becoming inaccessible or being deleted suppresses dependent content at read time until rereviewed. A generated wiki is never the authority for live task status.

Store server-recorded evidence dependencies on document-assisted chat turns. Before returning history or sending prior turns to a model, recheck those dependencies; hide the whole dependent turn when access is lost. For document-assisted conversations rebuild context from authorized server history rather than trusting client-supplied prior messages. Scope project answers to project history and clear the client context on project switch or permission loss. Preserve the existing 30-day chat retention and independent retention of task comments and change history. Already downloaded files and answers already delivered to an external client cannot be recalled.

## Implementation backlog and release gates

| Phase | Deliverable and dependencies | Acceptance gate |
| --- | --- | --- |
| 1. Private library | Schema, optional storage settings, object adapter, permission checks, upload/version/download, archive, task links and Documents UI. | Existing installation starts with feature off. Member uploads and links one file to two tasks. Guest and another project's member cannot infer its title, count or bytes through UI, REST or MCP. Concurrent revisions and failed object/DB writes converge safely. |
| 2. Extraction and search | Worker, jobs, four text formats, locators, current-version lexical search, processing states, retry UI. Depends on phase 1. | Replace a PDF during extraction, terminate and restart a worker, retry a corrupt file and inspect a scanned PDF. No duplicate published chunks or stale hits. Historical citations retain their version. |
| 3. Evidence-aware assistant — first user release | Screen context, reviewed tool catalogs, citations, model/export settings, history reauthorization and task-change preview. Depends on phase 2. | From Kanban ask the opening question; open the cited page and compare the live task. Repeat from WBS, with no matching source and after access loss. Test both session and token paths. |
| 4. Optional semantic search | Embeddings, pgvector migration, hybrid ranking and reindex. Independent of wiki once phase 3 passes. | Compare with lexical baseline using labeled multilingual questions, paraphrases and exact task IDs. Enable only where recall improves without losing exact matches or leaking access. Verify operation with embeddings disabled or unavailable. |
| 5. Reviewed wiki and selective sharing | Draft queue, change review, revisions, citation invalidation, followed by opt-in sharing for public-intake guests. | Review a generated draft, edit a paragraph, replace or restrict a source. Manual edits survive, inaccessible text disappears across all surfaces and guests only see explicitly shared material. |

Build fixtures with two private projects, a public-intake project, overlapping members, a system administrator, a removed member and a revoked token. Add object-store adapter contract tests and PostgreSQL integration tests to the normal check. Run native API/worker plus S3-compatible integration tests separately. Exercise desktop UI flows and three locales. Start rollout on one opted-in project, first enabling storage, then retrieval and finally model processing. Track queue age, retries, orphan bytes, processing time, search latency, citation validity, retrieval quality and model cost without logging raw documents or prompts. Test restoring database and matching object versions together. Feature switches should stop new work or model egress without dropping data.

**Sizing decisions before production.** Measure document count, maximum and typical size, Korean/scanned PDF share and acceptable index delay on a representative internal corpus. Set quotas, retention, embedding budget and latency targets from those measurements. First-release defaults proposed here are members-only documents, local lexical indexing, optional approved model processing, and no automatic wiki publication.
