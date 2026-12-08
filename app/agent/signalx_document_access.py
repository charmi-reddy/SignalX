import json
import boto3

import signalx_policy_authorization as policy

BUCKET = "signalx-dataset-2026"
REGION = "ap-southeast-2"
MANIFEST_KEY = "processed/document_classifications.json"


def load_manifest():
    s3 = boto3.client("s3", region_name=REGION)
    response = s3.get_object(Bucket=BUCKET, Key=MANIFEST_KEY)
    return json.loads(response["Body"].read().decode("utf-8"))


def get_classification(source_key, manifest=None):
    manifest = manifest or load_manifest()

    # Only allow documents from the approved dataset source prefix.
    allowed_prefix = "spreadsheet-bench-v2-modified/sources/"
    if not isinstance(source_key, str) or not source_key.startswith(allowed_prefix):
        return "unclassified"

    document = manifest.get("documents", {}).get(source_key, {})
    return document.get(
        "classification",
        manifest.get("default_classification", "unclassified")
    )


def authorize_document(source_key, principal, action="read", manifest=None):
    classification = get_classification(source_key, manifest)

    result = policy.authorize(
        principal=principal,
        action=action,
        classification=classification,
        resource=source_key
    )

    return {
        "source": source_key,
        "classification": classification,
        **result
    }
