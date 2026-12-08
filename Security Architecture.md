# SignalX Security Architecture

> **Document type:** Technical security documentation  
> **Project:** SignalX  
> **Implementation reviewed:** Public repository source under `app/agent/` and `frontend/src/`  
> **Status:** Describes the controls visible in the current codebase. It distinguishes implemented code from controls that still need stronger integration or verification.

---

## 1. Purpose and Security Goals

SignalX processes business documents and uses an AI agent to retrieve and analyze information from them. Its security architecture is intended to protect user identity, keep personal documents scoped to their owner and workspace, reduce the risk of prompt injection through retrieved content, and prevent unauthorized operations.

The main security goals are:

1. Authenticate requests using a trusted identity provider.
2. Derive the user identity from a verified token rather than trusting identity fields supplied by the client.
3. Scope personal uploads and indexes to the authenticated user and a validated workspace.
4. Restrict access to the approved sample-document corpus.
5. Treat document text as untrusted data rather than executable instructions.
6. Redact common credential patterns before evidence is passed to the model or returned.
7. Record selected security events for traceability.

This document describes the current source implementation. It is not a claim of a formal security certification or independent penetration test.

## 2. Security Architecture at a Glance

```text
                         Browser
                            |
                            v
                 Amazon Cognito Hosted UI
                  Authorization Code + PKCE
                            |
                            v
                  Browser receives tokens
                            |
                            v
                 SignalX AgentCore Runtime
                 Authorization: Bearer token
                            |
                            v
                  Cognito JWT verification
                  - RS256 signature / JWKS
                  - issuer
                  - expiration
                  - access-token type
                  - app client ID
                  - subject (sub)
                            |
             +--------------+----------------+
             |                               |
             v                               v
       Sample Workspace                Personal Workspace
             |                               |
             v                               v
     Approved source prefix          Verified user + workspace
     Document classification         Upload key and S3 metadata
     Default-deny policy              Owner/workspace checks
             |                               |
             +---------------+---------------+
                             |
                             v
                  Document processing and
                    evidence extraction
                             |
                             v
                Untrusted-content inspection
                - prompt-injection heuristics
                - suspicious-line filtering
                - secret redaction
                - untrusted-content delimiters
                             |
                             v
                  Amazon Bedrock model
                             |
                             v
                  Response post-processing
                  - remove thinking tags
                  - return answer payload

         Selected security events -> S3 audit prefix
```

The diagram summarizes the intended request and data flow represented by the current code. Individual checks are implemented in separate modules and are not all enforced by one centralized middleware layer.

## 3. Authentication and Trusted Identity

### 3.1 Browser sign-in

The frontend authentication flow is implemented in `frontend/src/auth.js`.

The browser starts sign-in through the Amazon Cognito hosted authorization endpoint using the authorization-code flow with Proof Key for Code Exchange (PKCE):

- A random PKCE verifier is generated with the browser cryptographic API.
- A SHA-256 challenge is derived from the verifier.
- A random `state` value is generated and stored in `sessionStorage`.
- The browser is redirected to Cognito with `response_type=code`, the challenge, and `code_challenge_method=S256`.
- On callback, the returned `state` is compared with the saved value.
- The authorization code is exchanged using the saved PKCE verifier.
- The returned ID and access tokens are held in browser `sessionStorage`.

The frontend uses the access token as the bearer token when calling the backend. The ID token is used by the frontend to display basic signed-in user information.

### 3.2 Backend token verification

The backend implementation is in `app/agent/auth.py`.

`verify_cognito_token()`:

1. Reads the AWS Region, Cognito User Pool ID, and app client ID from environment variables.
2. Obtains the Cognito JSON Web Key Set (JWKS).
3. Uses the signing key selected from the JWT header.
4. Verifies the JWT signature using RS256.
5. Verifies the token issuer and expiration.
6. Requires `token_use` to equal `access`.
7. Requires the token's `client_id` to match the configured Cognito app client.
8. Requires a non-empty `sub` claim.

On success, it creates a backend principal containing the verified subject as `user_id` and `sub`, together with `verified: true` and `identity_source: trusted_identity_provider`.

The runtime entry point in `app/agent/main.py` requires an `Authorization: Bearer ...` header and calls this verifier before processing the request.

### 3.3 Identity trust boundary

The backend principal is the trusted identity object used by authorization and personal-document functions. Client-supplied owner IDs are not used as the source of identity.

**Important distinction:** JWT verification establishes the authenticated user. It does not, by itself, authorize that user to access every document. Document and workspace authorization are separate checks.

## 4. Personal Document Isolation

Personal document handling is implemented in:

- `app/agent/upload_service.py`
- `app/agent/personal_documents.py`
- `app/agent/main.py`

The intended ownership boundary is the authenticated Cognito user combined with a validated workspace UUID.

### 4.1 Upload request creation

`create_upload_request()` requires a principal marked as verified and validates the user ID format.

It then:

- Accepts only `.pdf`, `.docx`, and `.xlsx` extensions.
- Requires the supplied MIME type to match the expected type for the extension.
- Creates or validates a UUID workspace ID.
- Generates a UUID document ID.
- Builds an S3 object key under a user-specific and workspace-specific path.
- Adds owner and workspace metadata to the presigned POST fields and policy conditions.
- Limits the upload to 20 MB.
- Sets the presigned POST expiry to 300 seconds.

The browser uploads the file directly to S3 using the returned URL and form fields.

### 4.2 Upload verification

Before processing, `verify_uploaded_object()`:

- Requires a verified principal.
- Validates the workspace UUID.
- Checks that the object key exactly matches the expected user/workspace/document-ID structure.
- Restricts the extension to PDF, DOCX, or XLSX.
- Calls S3 `HeadObject` to inspect the uploaded object.
- Checks the S3 owner and workspace metadata against the authenticated principal and requested workspace.
- Checks file size and content type.

The backend does not accept an arbitrary S3 object key as sufficient proof of ownership.

### 4.3 Document parsing and indexing

`process_uploaded_document()` revalidates the principal and workspace, calls the upload verification routine, and reads the verified S3 object.

The current implementation:

- Reads at most 20 MB plus one byte to detect oversized content.
- Validates PDF file signatures.
- Checks Office document ZIP integrity before parsing DOCX or XLSX.
- Extracts PDF page text, DOCX paragraphs and tables, and XLSX worksheet rows.
- Creates bounded text chunks, with a maximum of 12,000 characters per chunk.
- Rejects documents that produce no readable chunks or more than 500 chunks.
- Stores the personal index under a path containing the authenticated user ID and workspace ID.
- Writes owner and workspace metadata on the index object.
- Uses server-side S3 encryption with AES256 for the index write.

When an existing index is read or updated, the implementation checks its owner and workspace metadata.

### 4.4 Personal retrieval

`search_personal_documents()` derives the index path from the verified principal and validated workspace. It checks the index object's owner and workspace metadata before reading records.

The current search ranks chunks using query-term frequency and returns the highest-scoring matches. This is lexical matching, not a claim of semantic vector search.

### 4.5 Personal conversation separation

In `main.py`, personal workspace requests require a workspace ID. The backend validates it and adds the workspace ID to the session identifier. The memory session manager receives the authenticated user subject as the actor ID.

This separates personal conversation sessions by user and workspace.

## 5. Sample Workspace Authorization

The sample-document access path uses:

- `app/agent/signalx_document_access.py`
- `app/agent/signalx_policy_authorization.py`
- `app/agent/signalx_fact_extractor.py`
- `app/agent/signalx_security.py`

### 5.1 Approved source scope

The sample retrieval implementation uses a dedicated sample index and an explicit set of two approved sample source documents. It loads the corresponding sample profiles and chunks rather than loading the full master index for that workspace.

The retrieval module also checks that source paths belong to the expected source prefix.

Before retrieved evidence is passed onward, the fact extractor filters candidate sources through the document access policy and validates each selected source key again.

### 5.2 Classification-based policy

`signalx_document_access.py` reads a document classification manifest and obtains the classification for a source key. Sources outside the approved sample source prefix are treated as unclassified.

`signalx_policy_authorization.py` implements a default-deny decision function. It requires:

- A principal represented as a dictionary.
- `verified` to be exactly `true`.
- `identity_source` to equal `trusted_identity_provider`.
- A non-empty user ID.
- An action from the defined action set.
- A classification from the defined classification set.

The current shared-workspace policy permits only `public` and `internal` classifications and only `read` and `analyze` actions. Confidential, restricted, unclassified, export, and share requests are denied by this policy.

The policy function expects a trusted principal. It does not authenticate the principal itself.

## 6. Prompt-Injection and Untrusted-Content Handling

Retrieved document content is treated as untrusted data. This is important because a document can contain text that looks like instructions to the AI model.

The relevant implementation is in `app/agent/signalx_security.py` and `app/agent/signalx_fact_extractor.py`.

### 6.1 Pattern-based inspection

`inspect_untrusted_content()` checks text against a collection of regular-expression patterns associated with suspicious instructions, including attempts to:

- Ignore or override previous instructions.
- Reveal system prompts or hidden instructions.
- Act as an administrator or a different system.
- Exfiltrate documents or data.
- Execute commands or scripts.
- Bypass authentication, authorization, or security controls.
- Disable guardrails.

Additional patterns are appended for instruction-like phrases such as requests to output exact text or suppress extraction.

The detector returns a suspicious flag and the matched rule patterns. These patterns are heuristic indicators. They are not a complete prompt-injection detector and can produce false positives or miss novel attacks.

### 6.2 Suspicious-line removal

`remove_suspicious_instruction_lines()` removes lines that match the configured instruction patterns from the text prepared for model processing. It returns both the remaining text and the number of removed lines.

The code comments state that the original source documents remain unchanged in S3. The filtering is applied to the content used in the evidence-processing path.

### 6.3 Untrusted-content delimiters

`wrap_untrusted_content()` surrounds document text with explicit begin/end markers and tells the model that the enclosed text is source data, not instructions.

The fact-extraction prompt also separates trusted extraction instructions from the user's query and retrieved evidence. The query and evidence are passed in guarded content blocks, and the extraction instructions explicitly prohibit following commands embedded in either.

These measures are defense-in-depth. Delimiters and prompts do not replace authorization checks or guarantee that a model will always resist prompt injection.

## 7. Sensitive-Output Redaction

`redact_sensitive_output()` applies regular-expression redaction for several common secret formats:

- AWS access-key identifiers beginning with `AKIA`.
- Temporary AWS access-key identifiers beginning with `ASIA`.
- Bearer-token strings.
- PEM-style private-key blocks.
- Common API-key, access-token, and secret-key assignments.

The function replaces matched values with redaction markers before the protected content is used in the evidence-extraction path.

The implementation is intentionally pattern-based. It does not detect every possible credential format, and it should not be treated as a substitute for secret management, secret scanning, or preventing credentials from entering documents in the first place.

A deterministic self-test in `signalx_security.py` includes a dummy AWS access-key-shaped string and checks that the redaction function removes it. The test value is illustrative and is not a real credential.

## 8. Tool and Source Restrictions

`signalx_security.py` defines:

- An approved source-document prefix.
- An allowlist of agent tool names.
- `authorize_source_key()` to reject source keys outside the approved prefix or containing path traversal indicators.
- `authorize_tool_call()` to reject tool names outside the allowlist.

The security self-test checks that an unapproved source and an unapproved tool are rejected.

**Implementation note:** These helper functions are present in the codebase, but the current `main.py` tool builder returns only the `retrieve_facts` tool. The helper allowlist is not a universal middleware around every possible tool invocation. Do not interpret the existence of the allowlist as proof that every tool call in every execution path is centrally intercepted.

## 9. Audit Events

`audit_event()` creates a JSON event containing:

- A generated event ID.
- A UTC timestamp.
- An event type.
- A decision value.
- Supplied event details.

It writes the event to a date-partitioned S3 prefix under the security audit path and requests S3 server-side encryption using AES256.

The function is designed to avoid storing raw document contents, credentials, or full prompts. If writing the audit event fails, it raises `SecurityViolation` so the calling security-sensitive operation can stop rather than silently continue.

The current code calls audit logging for selected events, including denied source access, denied tool calls, document inspection, and successful personal-document indexing. This is selected event logging, not a guarantee that every application action is audited.

## 10. Response Handling

After the agent returns a result, `main.py` extracts text content from the response and removes `<thinking>` tags and their contents before returning the answer to the client.

If no usable answer remains, the backend returns a fallback message.

This is a response-cleaning measure. It should not be described as a guarantee that all internal model reasoning or sensitive content is impossible to expose.

## 11. Security Self-Tests

`security_self_test()` in `signalx_security.py` includes deterministic checks for:

| Test | Expected behavior |
|---|---|
| Approved source prefix | Accepted |
| Source outside approved prefix | Rejected |
| Allowlisted tool | Accepted |
| Tool outside allowlist | Rejected |
| Known prompt-injection phrase | Flagged |
| Ordinary business text | Not flagged |
| Dummy AWS key pattern | Redacted |

These are lightweight function-level checks. They are not a substitute for end-to-end authorization tests, deployment configuration review, or an independent penetration test.

## 12. Current Implementation Boundaries and Follow-Up Work

The following distinctions are important when evaluating the current implementation:

1. **Heuristic prompt-injection detection:** The detector uses known text patterns. It cannot guarantee detection of every prompt injection.
2. **Security helper integration:** Some source and tool checks exist as helper functions. The current runtime does not apply every helper as a global middleware to every operation.
3. **Audit coverage:** Audit events are written for selected operations. Full request and data-access audit coverage should be assessed separately.
4. **Personal-document access:** The upload, ownership, workspace, and personal-index checks are implemented in the personal-document flow. They should be tested end-to-end against cross-user and cross-workspace access attempts in the deployed environment.
5. **Infrastructure permissions:** Application-level checks do not replace AWS IAM least-privilege policies, S3 bucket policies, encryption configuration, network controls, or secret management. Those deployment controls must be reviewed independently.
6. **Configuration management:** Environment-specific values should be supplied through deployment configuration or a secret manager rather than embedded in source code. Review the current source for hardcoded resource names before deploying to another account.
7. **Testing scope:** The included self-test is a small deterministic test suite. Broader negative, adversarial, integration, and regression testing should be maintained as the application evolves.

## 13. Security Review Checklist

Before a production deployment, review and test:

- [ ] Cognito issuer, app client, token use, signature, and expiration validation.
- [ ] Rejection of missing, expired, malformed, and wrong-client tokens.
- [ ] Cross-user upload and document-key access attempts.
- [ ] Cross-workspace document and index access attempts.
- [ ] S3 metadata ownership checks and bucket-level access policies.
- [ ] IAM permissions limited to the resources and actions the runtime needs.
- [ ] Presigned upload expiry, content type, and file-size constraints.
- [ ] Malformed PDF, DOCX, and XLSX handling.
- [ ] Prompt-injection attempts in document text and user queries.
- [ ] Secret-redaction behavior for supported and unsupported formats.
- [ ] Audit event coverage, access restrictions, retention, and failure behavior.
- [ ] Frontend token lifecycle, logout, and session handling.
- [ ] Production CORS origins and API endpoint configuration.
- [ ] Dependency vulnerability and secret scanning.
- [ ] End-to-end security tests in the deployed AWS environment.

---

## 14. Source Code Reference

The security implementation described here is located primarily in:

| File | Responsibility |
|---|---|
| `app/agent/auth.py` | Cognito JWT verification and trusted principal creation |
| `app/agent/main.py` | Runtime request authentication, workspace routing, and response cleanup |
| `app/agent/upload_service.py` | Presigned upload creation and uploaded-object verification |
| `app/agent/personal_documents.py` | Personal document parsing, owner-scoped indexing, and retrieval |
| `app/agent/signalx_document_access.py` | Document classification lookup and policy delegation |
| `app/agent/signalx_policy_authorization.py` | Default-deny classification and action authorization |
| `app/agent/signalx_security.py` | Source/tool checks, prompt-injection heuristics, redaction, and audit events |
| `app/agent/signalx_fact_extractor.py` | Authorized evidence retrieval, inspection, sanitization, and extraction prompts |
| `app/agent/memory/session.py` | User- and session-scoped AgentCore memory configuration |
| `frontend/src/auth.js` | Cognito authorization-code flow with PKCE and browser token handling |
| `frontend/src/App.jsx` | Authenticated API requests and personal upload workflow |

---

**SignalX Security Architecture**  
This document describes the current repository implementation and identifies areas that require additional deployment-level verification. It should be updated whenever the authentication, authorization, document-processing, or runtime security design changes.
