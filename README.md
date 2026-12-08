# SignalX

**AI-powered document intelligence and evidence analysis built with Amazon Bedrock AgentCore.**

SignalX is a document intelligence platform that processes uploaded documents and turns their contents into structured evidence for retrieval, comparison, and analysis. The project combines a React frontend, Python backend services, document-processing components, and an AI agent configured for Amazon Bedrock AgentCore.

---

## What SignalX Does

SignalX is designed to help users work with information spread across document collections.

Its main workflow is organized around:

1. **Document ingestion** — accepting supported document formats and extracting their contents.
2. **Evidence processing** — transforming document content into structured evidence records.
3. **Information extraction** — extracting facts and generating findings from processed evidence.
4. **Retrieval and comparison** — finding relevant information and comparing evidence across documents.
5. **Access control** — applying authentication and user-scoped authorization to document workflows.

## Features

### Document intelligence
- Supports document-processing workflows for PDF, DOCX, and XLSX files.
- Extracts structured evidence from document content.
- Includes components for fact extraction and finding generation.
- Provides evidence retrieval and comparison components.

### AI agent
- Uses Amazon Bedrock AgentCore for the agent runtime.
- Includes AgentCore configuration for semantic and episodic memory.
- Connects document-processing and evidence-oriented components to the agent workflow.

### Security and privacy
- Includes Amazon Cognito and JWT authentication components.
- Implements user-scoped document access checks.
- Includes policy and tool-call authorization components.
- Inspects untrusted content for prompt-injection indicators.
- Includes sensitive-output redaction.

A separate security architecture document will describe these controls and their design in more detail.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | React, JavaScript, Vite |
| Backend | Python |
| AI and agent runtime | Amazon Bedrock, Amazon Bedrock AgentCore |
| Cloud platform | Amazon Web Services (AWS) |
| Authentication | Amazon Cognito, JWT |
| Infrastructure as Code | AWS CDK, TypeScript |
| Document processing | OpenPyXL, python-docx, pdfplumber |

---

## Architecture Overview

```text
                         User
                           |
                           v
                    React Frontend
                           |
                           v
                Amazon Cognito Authentication
                           |
                           v
                     Python Backend
                           |
             +-------------+-------------+
             |             |             |
             v             v             v
       Document         Security      Evidence
       Processing       Controls      Retrieval
             |             |             |
             +-------------+-------------+
                           |
                           v
                Amazon Bedrock AgentCore
                           |
                           v
              Structured Evidence and Results
```

The application separates the user interface, backend processing, security checks, and agent runtime configuration. The exact AWS resources and deployment settings depend on the environment in which SignalX is deployed.

---

## Repository Structure

```text
SignalX/
├── agentcore/
│   ├── agentcore.json
│   └── cdk/
│       ├── bin/
│       │   └── cdk.ts
│       └── lib/
│           └── cdk-stack.ts
├── app/
│   └── agent/
│       ├── auth.py
│       ├── main.py
│       ├── parse.py
│       ├── personal_documents.py
│       ├── upload_service.py
│       ├── signalx_comparison.py
│       ├── signalx_document_access.py
│       ├── signalx_emotional_security.py
│       ├── signalx_fact_extractor.py
│       ├── signalx_finding_generator_v2.py
│       ├── signalx_policy_authorization.py
│       ├── signalx_retrieval_v3.py
│       ├── signalx_security.py
│       ├── memory/
│       └── model/
└── frontend/
    ├── public/
    └── src/
        ├── App.jsx
        ├── App.css
        ├── auth.js
        ├── index.css
        └── main.jsx
```

---

## Getting Started

### Prerequisites

- Python compatible with the configured AgentCore runtime.
- Node.js and npm.
- An AWS account with permissions for the services used by the application.
- Amazon Cognito configuration for authentication.
- Required application and AWS environment variables.

### 1. Clone the repository

```bash
git clone https://github.com/charmi-reddy/SignalX.git
cd SignalX
```

### 2. Set up the frontend

```bash
cd frontend
npm install
npm run dev
```

### 3. Set up the backend

Open another terminal from the repository root:

```bash
cd app/agent
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

Configure the required AWS and Cognito environment variables in your local environment before running the backend. Do not commit local environment files or credentials.

> **Note:** These are initial development setup steps. Running the complete application also requires the appropriate AWS resources and environment-specific configuration.

---

## AgentCore and Infrastructure

The `agentcore/` directory contains the AgentCore project configuration and AWS CDK source.

The current AgentCore configuration specifies:

- Amazon Bedrock as the model provider.
- A Python runtime with `main.py` as the entry point.
- HTTP as the runtime protocol.
- Semantic and episodic memory strategies.

Deployment requires an AWS environment configured with the appropriate Amazon Bedrock AgentCore access, IAM permissions, and application settings. Review and adapt environment-specific configuration before deploying.

---

## Security

Security is a core design consideration in SignalX. The codebase includes authentication, document access, policy authorization, tool authorization, prompt-injection inspection, and sensitive-output redaction components.

Uploaded documents are intended to remain private to their respective users. Authorization decisions should be based on verified identity rather than ownership values supplied by the client.

A dedicated **Security Architecture** document will be added to explain the security model, trust boundaries, access-control flow, and security testing approach in greater detail.

---

## Data and Secrets

This public repository contains application source code and selected infrastructure code. It does not include production datasets or user-uploaded documents.

Never commit:
- AWS access keys, secret keys, or session credentials.
- Cognito client secrets or private authentication configuration.
- `.env` files or other environment-specific configuration.
- User-uploaded documents or private datasets.
- Processed production evidence, personal records, or audit logs.
- Deployment archives, runtime state, or local build artifacts.

Use your own AWS resources and local environment configuration when running or deploying SignalX.

---

## Project Status

SignalX has been developed and deployed using Amazon Bedrock AgentCore. This repository provides the application source code and selected infrastructure code for technical review and project demonstration. Running the complete application may require environment-specific configuration that is intentionally not included.

---

## Author

**Charmi Reddy**

- GitHub: [@charmi-reddy](https://github.com/charmi-reddy)

---

**SignalX** — AI-powered document intelligence and evidence analysis.
