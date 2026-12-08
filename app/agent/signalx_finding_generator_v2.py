import boto3
import json
import sys
import uuid
from datetime import datetime, timezone

BUCKET = "signalx-dataset-2026"
REGION = "ap-southeast-2"

INPUT_PREFIX = "processed/comparisons/"
OUTPUT_PREFIX = "processed/findings/"

s3 = boto3.client("s3", region_name=REGION)


def latest_json(prefix):
    paginator = s3.get_paginator("list_objects_v2")
    objects = []

    for page in paginator.paginate(
        Bucket=BUCKET,
        Prefix=prefix
    ):
        for item in page.get("Contents", []):
            if item["Key"].endswith(".json"):
                objects.append(item)

    if not objects:
        raise RuntimeError(f"No JSON files found under {prefix}")

    objects.sort(
        key=lambda item: item["LastModified"],
        reverse=True
    )

    return objects[0]["Key"]


def load_report(key=None):
    if key is None:
        key = latest_json(INPUT_PREFIX)

    response = s3.get_object(
        Bucket=BUCKET,
        Key=key
    )

    report = json.loads(response["Body"].read())

    if not isinstance(report.get("entity_comparisons"), list):
        raise ValueError("Invalid comparison report.")

    return key, report


def make_evidence(
    entity,
    value,
    unit,
    source,
    location,
    quotation
):
    if not source or not location or not quotation:
        return None

    value_text = str(value).strip() if value is not None else None
    unit_text = str(unit).strip() if unit else None

    # Preserve an explicitly stated percentage unit.
    if value_text and value_text.endswith("%"):
        unit_text = "percent"

    return {
        "entity": entity,
        "value": value_text,
        "unit": unit_text,
        "source": source,
        "location": location,
        "quotation": quotation
    }


def evidence_from_side(side):
    return make_evidence(
        side.get("entity"),
        side.get("value"),
        side.get("unit"),
        side.get("source"),
        side.get("location"),
        side.get("evidence")
    )


def make_finding(
    finding_type,
    title,
    status,
    what_was_found,
    why_it_matters,
    recommended_action,
    evidence,
    severity="unrated"
):
    # Every finding must have at least one valid source reference.
    valid_evidence = [
        item for item in evidence
        if item is not None
    ]

    if not valid_evidence:
        return None

    return {
        "finding_id": str(uuid.uuid4()),
        "finding_type": finding_type,
        "status": status,
        "severity": severity,
        "title": title,
        "what_was_found": what_was_found,
        "why_it_matters": why_it_matters,
        "recommended_action": recommended_action,
        "evidence": valid_evidence
    }


def generate_comparison_finding(comparison, item):
    attribute = item["attribute"]
    status = item["status"]

    if status == "different_values":
        left = item["left"]
        right = item["right"]

        left_value = left["value"]
        right_value = right["value"]

        left_unit = left.get("unit")
        right_unit = right.get("unit")

        left_display = (
            f"{left_value} {left_unit}"
            if left_unit and str(left_value).casefold() != str(left_unit).casefold()
            else str(left_value)
        )

        right_display = (
            f"{right_value} {right_unit}"
            if right_unit and str(right_value).casefold() != str(right_unit).casefold()
            else str(right_value)
        )

        title = (
            f"{attribute.replace('_', ' ').title()} "
            f"differs between {comparison['entity_a']} "
            f"and {comparison['entity_b']}"
        )

        evidence = [
            evidence_from_side(left),
            evidence_from_side(right)
        ]

        return make_finding(
            finding_type="informational_comparison",
            title=title,
            status="different_values_across_entities",
            severity="informational",
            what_was_found=(
                f"{comparison['entity_a']} has {left_display}. "
                f"{comparison['entity_b']} has {right_display}."
            ),
            why_it_matters=(
                "This establishes a factual difference between two "
                "separate entities. The difference alone does not "
                "establish a contradiction, error, or business risk."
            ),
            recommended_action=(
                "No corrective action is indicated by this difference "
                "alone. Confirm that both entities are being compared "
                "on the intended basis before drawing further conclusions."
            ),
            evidence=evidence
        )

    if status == "missing_on_one_side":
        left_values = item.get("left_values", [])
        right_values = item.get("right_values", [])

        left_missing = not left_values
        missing_entity = (
            comparison["entity_a"]
            if left_missing
            else comparison["entity_b"]
        )

        available_entity = (
            comparison["entity_b"]
            if left_missing
            else comparison["entity_a"]
        )

        available_values = (
            right_values if left_missing else left_values
        )

        available_evidence = [
            make_evidence(
                entry.get("entity", available_entity),
                entry.get("value"),
                entry.get("unit"),
                entry.get("source"),
                entry.get("location"),
                entry.get("evidence")
            )
            for entry in item.get("available_evidence", [])
        ]

        available_description = ", ".join(
            str(entry.get("value"))
            + (
                f" {entry.get('unit')}"
                if entry.get("unit")
                else ""
            )
            for entry in available_values
        )

        return make_finding(
            finding_type="extraction_gap",
            title=(
                f"{attribute.replace('_', ' ').title()} "
                f"not extracted for {missing_entity}"
            ),
            status="not_extracted_from_retrieved_evidence",
            severity="unrated",
            what_was_found=(
                f"No {attribute.replace('_', ' ')} value was present "
                f"in the extracted facts for {missing_entity}. "
                f"The extracted facts for {available_entity} contain "
                f"{available_description or 'a value for this attribute'}."
            ),
            why_it_matters=(
                "The current extraction does not provide this value "
                "for both entities. This does not establish that the "
                "information is absent from the original documents."
            ),
            recommended_action=(
                f"If this attribute is required, perform targeted "
                f"retrieval against {missing_entity}'s original "
                f"documents and inspect the relevant source locations."
            ),
            evidence=available_evidence
        )

    if status == "not_directly_comparable":
        evidence = [
            evidence_from_side(item.get("left", {})),
            evidence_from_side(item.get("right", {}))
        ]

        return make_finding(
            finding_type="comparison_limitation",
            title=(
                f"{attribute.replace('_', ' ').title()} "
                "cannot be directly compared"
            ),
            status="incompatible_value_formats_or_units",
            severity="unrated",
            what_was_found=(
                "Values were extracted for both entities, but their "
                "formats or units are not directly comparable."
            ),
            why_it_matters=(
                "Comparing incompatible units or value types could "
                "produce a misleading result."
            ),
            recommended_action=(
                "Verify the original units and meanings before "
                "attempting a comparison. Do not assume a conversion."
            ),
            evidence=evidence
        )

    return None


def generate_conflict_finding(conflict):
    evidence_a = conflict.get("evidence_a", {})
    evidence_b = conflict.get("evidence_b", {})

    evidence = [
        make_evidence(
            conflict.get("entity"),
            conflict.get("value_a"),
            None,
            evidence_a.get("source"),
            evidence_a.get("location"),
            evidence_a.get("quotation")
        ),
        make_evidence(
            conflict.get("entity"),
            conflict.get("value_b"),
            None,
            evidence_b.get("source"),
            evidence_b.get("location"),
            evidence_b.get("quotation")
        )
    ]

    return make_finding(
        finding_type="potential_contradiction",
        title=(
            f"Different {conflict['attribute'].replace('_', ' ')} "
            f"values found for {conflict['entity']}"
        ),
        status=conflict.get(
            "status",
            "potential_conflict_requires_review"
        ),
        severity="unrated",
        what_was_found=(
            f"Two different values were found for "
            f"{conflict['entity']} and "
            f"{conflict['attribute'].replace('_', ' ')}: "
            f"{conflict['value_a']} and {conflict['value_b']}."
        ),
        why_it_matters=(
            "The values may describe different dates, statuses, "
            "periods, or business contexts. A contradiction has "
            "not yet been confirmed."
        ),
        recommended_action=(
            "Inspect both original source locations and verify "
            "their dates, status, scope, and context before "
            "classifying this as a contradiction."
        ),
        evidence=evidence
    )


def build_summary(findings):
    counts = {}

    for finding in findings:
        category = finding["finding_type"]
        counts[category] = counts.get(category, 0) + 1

    parts = []

    if counts.get("informational_comparison"):
        parts.append(
            f"{counts['informational_comparison']} informational "
            "comparison(s)"
        )

    if counts.get("extraction_gap"):
        parts.append(
            f"{counts['extraction_gap']} extraction gap(s)"
        )

    if counts.get("potential_contradiction"):
        parts.append(
            f"{counts['potential_contradiction']} potential "
            "contradiction(s) requiring review"
        )

    if counts.get("comparison_limitation"):
        parts.append(
            f"{counts['comparison_limitation']} comparison "
            "limitation(s)"
        )

    if not parts:
        return "No reportable findings were generated."

    return (
        "SignalX identified " + ", ".join(parts)
        + ". Differences between separate entities are reported "
        "as comparisons, not contradictions. Missing extracted "
        "facts are not treated as proof that information is absent "
        "from the original documents."
    )


def build_report(input_key, comparison):
    findings = []

    for entity_comparison in comparison["entity_comparisons"]:
        for item in entity_comparison["attribute_comparisons"]:
            finding = generate_comparison_finding(
                entity_comparison,
                item
            )

            if finding:
                findings.append(finding)

    for conflict in comparison.get("potential_conflicts", []):
        finding = generate_conflict_finding(conflict)

        if finding:
            findings.append(finding)

    return {
        "schema_version": "2.0",
        "report_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generator": "deterministic_policy_engine",
        "input_comparison": input_key,
        "query": comparison.get("query"),
        "entities": comparison.get("entities_found", []),
        "executive_summary": build_summary(findings),
        "findings": findings,
        "finding_count": len(findings),
        "classification_counts": {
            category: sum(
                1 for finding in findings
                if finding["finding_type"] == category
            )
            for category in sorted({
                finding["finding_type"]
                for finding in findings
            })
        },
        "policy": {
            "cross_entity_differences_are_risks": False,
            "missing_extraction_is_proof_of_absence": False,
            "potential_conflicts_are_confirmed_contradictions": False,
            "unverified_business_severity_is_assigned": False,
            "source_evidence_required": True
        },
        "limitations": [
            "An extraction gap does not prove source-document absence.",
            "Differences across separate entities are not contradictions.",
            "Potential contradictions require source-level review.",
            "No financial impact or business risk is inferred from "
            "a value difference alone.",
            "This report does not calculate unstated values."
        ]
    }


def save_report(report):
    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    key = f"{OUTPUT_PREFIX}findings_v2_{timestamp}.json"

    body = json.dumps(
        report,
        ensure_ascii=False,
        indent=2,
        allow_nan=False
    ).encode("utf-8")

    s3.put_object(
        Bucket=BUCKET,
        Key=key,
        Body=body,
        ContentType="application/json",
        ServerSideEncryption="AES256"
    )

    return key


def print_report(report, key):
    print("\nSIGNALX FINDINGS V2")
    print("=" * 70)

    print(report["executive_summary"])

    for index, finding in enumerate(report["findings"], start=1):
        print(f"\n[{index}] {finding['title']}")
        print(f"Type: {finding['finding_type']}")
        print(f"Status: {finding['status']}")
        print(f"Severity: {finding['severity']}")

        print("\nWhat was found:")
        print(finding["what_was_found"])

        print("\nWhy it matters:")
        print(finding["why_it_matters"])

        print("\nRecommended action:")
        print(finding["recommended_action"])

        print("\nEvidence:")
        for evidence in finding["evidence"]:
            print(f"Entity: {evidence['entity']}")
            print(f"Source: {evidence['source']}")
            print(f"Location: {evidence['location']}")
            print(f"Quotation: {evidence['quotation']}")

    print("\nFINAL SUMMARY")
    print("=" * 70)
    print("Total findings:", report["finding_count"])
    print("Classification counts:", report["classification_counts"])
    print("Generator:", report["generator"])
    print(f"Saved: s3://{BUCKET}/{key}")


def main():
    input_key = sys.argv[1] if len(sys.argv) > 1 else None

    try:
        input_key, comparison = load_report(input_key)

        print("SignalX Deterministic Finding Generator V2")
        print(f"Input: s3://{BUCKET}/{input_key}")

        report = build_report(input_key, comparison)

        # Validate that every emitted finding has source evidence.
        for finding in report["findings"]:
            if not finding["evidence"]:
                raise ValueError(
                    "Finding without evidence detected. Upload cancelled."
                )

        output_key = save_report(report)
        print_report(report, output_key)

    except Exception as exc:
        print(
            f"Finding generation failed: "
            f"{type(exc).__name__}: {exc}"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
