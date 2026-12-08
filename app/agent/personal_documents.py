import io
import json
import re
import uuid
import zipfile
from collections import Counter

import boto3
import pdfplumber
from docx import Document
from openpyxl import load_workbook

import upload_service
import signalx_security as security

BUCKET = "signalx-dataset-2026"
REGION = "ap-southeast-2"
MAX_CHUNKS = 500
s3 = boto3.client("s3", region_name=REGION)


def _identity(principal, workspace_id):
    if not isinstance(principal, dict) or principal.get("verified") is not True:
        raise PermissionError("Verified sign-in required.")

    user_id = principal.get("user_id", "")
    if not re.fullmatch(r"[A-Za-z0-9-]{10,80}", user_id):
        raise PermissionError("Invalid authenticated identity.")

    try:
        workspace_id = str(uuid.UUID(workspace_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Invalid workspace ID.")

    return user_id, workspace_id


def _text(value):
    if value is None:
        return ""
    return str(value).strip()


def _make_chunk(source, file_type, location, content):
    content = _text(content)
    if not content:
        return None
    return {
        "source": source,
        "file_type": file_type,
        "location": location,
        "content": content[:12000],
    }


def _parse_pdf(source, data):
    chunks = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ""
            chunk = _make_chunk(source, "pdf", f"Page {number}", text)
            if chunk:
                chunks.append(chunk)
    return chunks


def _parse_docx(source, data):
    doc = Document(io.BytesIO(data))
    chunks = []

    paragraphs = [_text(p.text) for p in doc.paragraphs if _text(p.text)]
    for start in range(0, len(paragraphs), 5):
        chunk = _make_chunk(
            source, "docx", f"Paragraphs {start + 1}-{min(start + 5, len(paragraphs))}",
            "\n".join(paragraphs[start:start + 5])
        )
        if chunk:
            chunks.append(chunk)

    for table_no, table in enumerate(doc.tables, 1):
        rows = []
        for row in table.rows:
            values = [_text(cell.text) for cell in row.cells]
            if any(values):
                rows.append(" | ".join(values))
        for start in range(0, len(rows), 5):
            chunk = _make_chunk(
                source, "docx", f"Table {table_no}, rows {start + 1}-{min(start + 5, len(rows))}",
                "\n".join(rows[start:start + 5])
            )
            if chunk:
                chunks.append(chunk)
    return chunks


def _parse_xlsx(source, data):
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    chunks = []
    try:
        for sheet in workbook.worksheets:
            batch = []
            first_row = None
            last_row = None

            for row_no, row in enumerate(sheet.iter_rows(values_only=True), 1):
                values = [_text(value) for value in row]
                if not any(values):
                    continue

                if first_row is None:
                    first_row = row_no
                last_row = row_no
                batch.append(" | ".join(values))

                if len(batch) == 5:
                    chunk = _make_chunk(
                        source, "xlsx",
                        f"{sheet.title}!{first_row}:{last_row}",
                        "\n".join(batch)
                    )
                    if chunk:
                        chunks.append(chunk)
                    batch, first_row, last_row = [], None, None

            if batch:
                chunk = _make_chunk(
                    source, "xlsx",
                    f"{sheet.title}!{first_row}:{last_row}",
                    "\n".join(batch)
                )
                if chunk:
                    chunks.append(chunk)
    finally:
        workbook.close()
    return chunks


def _parse(source, content_type, data):
    extension = "." + source.rsplit(".", 1)[-1].lower()

    if extension == ".pdf":
        if not data.startswith(b"%PDF"):
            raise ValueError("The uploaded file is not a valid PDF.")
        return _parse_pdf(source, data)

    if extension in (".docx", ".xlsx"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if archive.testzip() is not None:
                    raise ValueError("The document archive is damaged.")
        except zipfile.BadZipFile as exc:
            raise ValueError("The uploaded Office document is invalid.") from exc

        if extension == ".docx":
            return _parse_docx(source, data)
        return _parse_xlsx(source, data)

    raise ValueError("Unsupported document type.")


def _index_key(user_id, workspace_id):
    return f"processed/personal/{user_id}/{workspace_id}/index.jsonl"


def process_uploaded_document(principal, document_key, workspace_id):
    user_id, workspace_id = _identity(principal, workspace_id)

    verified = upload_service.verify_uploaded_object(
        principal, document_key, workspace_id
    )

    response = s3.get_object(Bucket=BUCKET, Key=verified["document_key"])
    data = response["Body"].read(20 * 1024 * 1024 + 1)

    if len(data) > 20 * 1024 * 1024:
        raise ValueError("Uploaded document exceeds the size limit.")

    chunks = _parse(document_key, verified["content_type"], data)
    if not chunks:
        raise ValueError("No readable text was found in this document.")

    if len(chunks) > MAX_CHUNKS:
        raise ValueError("Document produced too many chunks to index safely.")

    index_key = _index_key(user_id, workspace_id)

    try:
        index_response = s3.get_object(Bucket=BUCKET, Key=index_key)
        index_metadata = index_response.get("Metadata", {})

        if (
            index_metadata.get("owner") != user_id
            or index_metadata.get("workspace") != workspace_id
        ):
            raise PermissionError("Personal index ownership verification failed.")

        existing = index_response["Body"].read()
        records = [
            json.loads(line)
            for line in existing.splitlines()
            if line.strip()
        ]
    except Exception as exc:
        if getattr(exc, "response", {}).get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
            records = []
        else:
            raise

    if any(item.get("source") == document_key for item in records):
        return {
            "status": "already_indexed",
            "document_key": document_key,
            "chunk_count": sum(1 for item in records if item.get("source") == document_key),
        }

    # Each index object is scoped to the authenticated user and workspace.
    records.extend(chunks)
    body = "\n".join(
        json.dumps(item, ensure_ascii=False) for item in records
    ).encode("utf-8")

    s3.put_object(
        Bucket=BUCKET,
        Key=index_key,
        Body=body,
        ContentType="application/x-ndjson",
        ServerSideEncryption="AES256",
        Metadata={"owner": user_id, "workspace": workspace_id},
    )

    security.audit_event(
        "personal_document_indexed",
        decision="ALLOW",
        source_key=document_key,
        chunk_count=len(chunks),
    )

    return {
        "status": "indexed",
        "document_key": document_key,
        "chunk_count": len(chunks),
        "index_key": index_key,
    }


def search_personal_documents(query, principal, workspace_id, limit=8):
    user_id, workspace_id = _identity(principal, workspace_id)
    index_key = _index_key(user_id, workspace_id)

    response = s3.get_object(Bucket=BUCKET, Key=index_key)
    metadata = response.get("Metadata", {})
    if metadata.get("owner") != user_id or metadata.get("workspace") != workspace_id:
        raise PermissionError("Personal index ownership verification failed.")

    records = [
        json.loads(line)
        for line in response["Body"].read().decode("utf-8").splitlines()
        if line.strip()
    ]

    terms = set(re.findall(r"[a-z0-9]{2,}", query.lower()))
    if not terms:
        return []

    ranked = []
    for item in records:
        content_terms = re.findall(
            r"[a-z0-9]{2,}", item.get("content", "").lower()
        )
        counts = Counter(content_terms)
        score = sum(counts[term] for term in terms)
        if score:
            ranked.append((score, item))

    ranked.sort(key=lambda pair: pair[0], reverse=True)

    return [
        {
            "entity_group": "Personal document",
            "chunk": item,
            "score": round(score / max(len(terms), 1), 4),
            "coverage": round(
                len(terms.intersection(set(re.findall(
                    r"[a-z0-9]{2,}", item.get("content", "").lower()
                )))) / len(terms), 4
            ),
        }
        for score, item in ranked[:limit]
    ]
