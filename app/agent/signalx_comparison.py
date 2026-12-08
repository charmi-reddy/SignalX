import boto3
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from collections import defaultdict

BUCKET = "signalx-dataset-2026"
REGION = "ap-southeast-2"

INPUT_PREFIX = "processed/facts/"
OUTPUT_PREFIX = "processed/comparisons/"

s3 = boto3.client("s3", region_name=REGION)


# Map synonymous attributes to a common comparison name.
ATTRIBUTE_ALIASES = {
    "bond issue date": "issue_date",
    "issue date": "issue_date",
    "issuance date": "issue_date",

    "bond maturity period": "bond_term",
    "bond term": "bond_term",
    "maturity period": "bond_term",
    "maturity": "bond_term",
    "tenor": "bond_term",

    "bond coupon rate": "coupon_rate",
    "coupon rate": "coupon_rate",
    "interest rate": "coupon_rate",

    "bond face value": "face_value",
    "face value": "face_value",
    "nominal value": "face_value",
    "par value": "face_value",

    "bond issue price": "issue_price",
    "issue price": "issue_price",
    "issuance price": "issue_price",

    "bond annual coupon payment": "annual_coupon_payment",
    "annual coupon payment": "annual_coupon_payment",
    "annual coupon": "annual_coupon_payment",
    "coupon payment": "annual_coupon_payment",
}


def normalize_attribute(attribute):
    key = re.sub(r"[^a-z0-9 ]", "", str(attribute).lower())
    key = re.sub(r"\s+", " ", key).strip()

    return ATTRIBUTE_ALIASES.get(
        key,
        key.replace(" ", "_")
    )


def normalize_unit(unit):
    if not unit:
        return None

    value = str(unit).strip().lower()

    aliases = {
        "$": "USD",
        "usd": "USD",
        "dollars": "USD",
        "dollar": "USD",
        "%": "percent",
        "percentage": "percent",
        "percent": "percent",
        "years": "years",
        "year": "years",
        "yrs": "years",
        "yr": "years",
    }

    return aliases.get(value, value)


def normalize_value(value, unit):
    """
    Produce a conservative comparison value.
    No currency conversion or inferred calculations are performed.
    """

    raw = str(value).strip()
    normalized_unit = normalize_unit(unit)

    number_match = re.fullmatch(
        r"[$]?\s*(-?\d[\d,]*(?:\.\d+)?)\s*%?",
        raw
    )

    if number_match:
        number = float(number_match.group(1).replace(",", ""))

        if raw.endswith("%") and normalized_unit is None:
            normalized_unit = "percent"

        return {
            "kind": "number",
            "value": number,
            "unit": normalized_unit
        }

    return {
        "kind": "text",
        "value": re.sub(r"\s+", " ", raw).casefold(),
        "unit": normalized_unit
    }


def values_comparable(left, right):
    if left["kind"] != right["kind"]:
        return False

    if left["unit"] != right["unit"]:
        return False

    return True


def values_equal(left, right):
    if not values_comparable(left, right):
        return False

    return left["value"] == right["value"]


def list_fact_files():
    paginator = s3.get_paginator("list_objects_v2")

    objects = []

    for page in paginator.paginate(
        Bucket=BUCKET,
        Prefix=INPUT_PREFIX
    ):
        for item in page.get("Contents", []):
            if item["Key"].endswith(".json"):
                objects.append(item)

    if not objects:
        raise RuntimeError("No extraction result files found in S3.")

    objects.sort(
        key=lambda item: item["LastModified"],
        reverse=True
    )

    return objects


def load_input(key=None):
    if key is None:
        objects = list_fact_files()
        key = objects[0]["Key"]

    response = s3.get_object(
        Bucket=BUCKET,
        Key=key
    )

    data = json.loads(response["Body"].read())

    if not isinstance(data.get("facts"), list):
        raise ValueError("Input file does not contain a facts array.")

    return key, data


def prepare_facts(facts):
    prepared = []

    for fact in facts:
        required = [
            "entity",
            "attribute",
            "value",
            "source",
            "location"
        ]

        if any(fact.get(field) is None for field in required):
            continue

        entity = str(fact["entity"]).strip()
        if not entity:
            continue

        attribute = normalize_attribute(fact["attribute"])
        unit = normalize_unit(fact.get("unit"))
        normalized = normalize_value(fact["value"], unit)

        prepared.append({
            "entity": entity,
            "attribute": attribute,
            "original_attribute": fact["attribute"],
            "value": fact["value"],
            "unit": unit,
            "normalized": normalized,
            "context": fact.get("context"),
            "evidence": fact.get("evidence"),
            "evidence_id": fact.get("evidence_id"),
            "source": fact["source"],
            "location": fact["location"]
        })

    return prepared


def compare_entities(facts):
    """
    Compare common attributes across distinct entities.
    Different entity values are differences, not contradictions.
    """

    by_entity = defaultdict(dict)

    for fact in facts:
        entity = fact["entity"]
        attribute = fact["attribute"]

        by_entity[entity].setdefault(attribute, [])

        by_entity[entity][attribute].append(fact)

    entities = sorted(by_entity.keys())
    comparisons = []

    for i in range(len(entities)):
        for j in range(i + 1, len(entities)):
            left_entity = entities[i]
            right_entity = entities[j]

            left_attributes = by_entity[left_entity]
            right_attributes = by_entity[right_entity]

            common = sorted(
                set(left_attributes) & set(right_attributes)
            )

            all_attributes = sorted(
                set(left_attributes) | set(right_attributes)
            )

            attribute_results = []

            for attribute in all_attributes:
                left_items = left_attributes.get(attribute, [])
                right_items = right_attributes.get(attribute, [])

                if not left_items or not right_items:
                    present = left_items or right_items

                    attribute_results.append({
                        "attribute": attribute,
                        "status": "missing_on_one_side",
                        "left_values": [
                            {
                                "value": item["value"],
                                "unit": item["unit"]
                            }
                            for item in left_items
                        ],
                        "right_values": [
                            {
                                "value": item["value"],
                                "unit": item["unit"]
                            }
                            for item in right_items
                        ],
                        "available_evidence": [
                            {
                                "entity": item["entity"],
                                "source": item["source"],
                                "location": item["location"],
                                "evidence": item["evidence"]
                            }
                            for item in present
                        ]
                    })
                    continue

                left = left_items[0]
                right = right_items[0]

                if not values_comparable(
                    left["normalized"],
                    right["normalized"]
                ):
                    status = "not_directly_comparable"
                elif values_equal(
                    left["normalized"],
                    right["normalized"]
                ):
                    status = "same_value"
                else:
                    status = "different_values"

                attribute_results.append({
                    "attribute": attribute,
                    "status": status,
                    "left": {
                        "entity": left_entity,
                        "value": left["value"],
                        "unit": left["unit"],
                        "source": left["source"],
                        "location": left["location"],
                        "evidence": left["evidence"]
                    },
                    "right": {
                        "entity": right_entity,
                        "value": right["value"],
                        "unit": right["unit"],
                        "source": right["source"],
                        "location": right["location"],
                        "evidence": right["evidence"]
                    }
                })

            comparisons.append({
                "entity_a": left_entity,
                "entity_b": right_entity,
                "common_attributes": common,
                "attribute_comparisons": attribute_results
            })

    return comparisons


def detect_potential_conflicts(facts):
    """
    Identify different values for the same entity and attribute.
    These are candidates for review, not automatically confirmed conflicts.
    """

    grouped = defaultdict(list)

    for fact in facts:
        key = (
            fact["entity"].casefold(),
            fact["attribute"]
        )
        grouped[key].append(fact)

    conflicts = []
    consistent = []

    for (entity_key, attribute), items in grouped.items():
        if len(items) < 2:
            continue

        entity_name = items[0]["entity"]

        pairs = []

        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                left = items[i]
                right = items[j]

                if not values_comparable(
                    left["normalized"],
                    right["normalized"]
                ):
                    continue

                if values_equal(
                    left["normalized"],
                    right["normalized"]
                ):
                    continue

                pairs.append((left, right))

        for left, right in pairs:
            left_context = str(left.get("context") or "").strip()
            right_context = str(right.get("context") or "").strip()

            same_context = (
                left_context.casefold() == right_context.casefold()
            )

            conflicts.append({
                "entity": entity_name,
                "attribute": attribute,
                "status": (
                    "potential_conflict_same_context"
                    if same_context
                    else "potential_conflict_context_needs_review"
                ),
                "value_a": left["value"],
                "value_b": right["value"],
                "context_a": left_context or None,
                "context_b": right_context or None,
                "evidence_a": {
                    "source": left["source"],
                    "location": left["location"],
                    "quotation": left["evidence"]
                },
                "evidence_b": {
                    "source": right["source"],
                    "location": right["location"],
                    "quotation": right["evidence"]
                },
                "review_note": (
                    "Different values were found. Confirm that both "
                    "facts refer to the same period, status, and business "
                    "meaning before declaring a contradiction."
                )
            })

        if not pairs:
            consistent.append({
                "entity": entity_name,
                "attribute": attribute,
                "status": "no_conflicting_values_detected",
                "evidence_count": len(items)
            })

    return conflicts, consistent


def build_report(input_key, extraction):
    facts = prepare_facts(extraction["facts"])

    entity_names = sorted({
        fact["entity"] for fact in facts
    })

    comparisons = compare_entities(facts)
    conflicts, consistent = detect_potential_conflicts(facts)

    report = {
        "schema_version": "1.0",
        "report_id": str(uuid.uuid4()),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_extraction": input_key,
        "query": extraction.get("query"),
        "entities_found": entity_names,
        "fact_count": len(facts),
        "entity_comparisons": comparisons,
        "potential_conflicts": conflicts,
        "consistent_attributes": consistent,
        "limitations": [
            "Missing means not found in retrieved evidence, not proof "
            "that the fact does not exist.",
            "Different values across different entities are not "
            "contradictions.",
            "Potential conflicts require review of date, status, "
            "scope, and context.",
            "No unstated values or calculations have been inferred."
        ]
    }

    return report


def save_report(report):
    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    key = f"{OUTPUT_PREFIX}comparison_{timestamp}.json"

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


def print_report(report, output_key):
    print("\nSIGNALX COMPARISON REPORT")
    print("=" * 70)

    print("Entities:", ", ".join(report["entities_found"]))
    print("Facts compared:", report["fact_count"])

    for comparison in report["entity_comparisons"]:
        print(
            f"\n{comparison['entity_a']}  vs  "
            f"{comparison['entity_b']}"
        )
        print("-" * 70)

        for item in comparison["attribute_comparisons"]:
            status = item["status"]
            attribute = item["attribute"]

            if status == "missing_on_one_side":
                left = item["left_values"]
                right = item["right_values"]

                print(f"{attribute}:")
                print(f"  {comparison['entity_a']}: {left or 'Not found'}")
                print(f"  {comparison['entity_b']}: {right or 'Not found'}")

            elif status in {"same_value", "different_values"}:
                print(
                    f"{attribute}: {item['left']['value']} "
                    f"vs {item['right']['value']} "
                    f"[{status}]"
                )

            else:
                print(f"{attribute}: {status}")

    print("\nPOTENTIAL CONFLICTS")
    print("-" * 70)

    if not report["potential_conflicts"]:
        print("No potential conflicts detected.")
    else:
        for item in report["potential_conflicts"]:
            print(
                f"{item['entity']} | {item['attribute']} | "
                f"{item['value_a']} vs {item['value_b']}"
            )
            print(f"Status: {item['status']}")
            print(f"Source A: {item['evidence_a']['source']}")
            print(f"Location A: {item['evidence_a']['location']}")
            print(f"Source B: {item['evidence_b']['source']}")
            print(f"Location B: {item['evidence_b']['location']}")

    print("\nCONSISTENCY CHECKS")
    print("-" * 70)
    print(
        "Same-entity attributes without conflicting values:",
        len(report["consistent_attributes"])
    )

    print("\nSaved report:")
    print(f"s3://{BUCKET}/{output_key}")


def main():
    print("SignalX Cross-Source Comparison Engine")

    input_key = sys.argv[1] if len(sys.argv) > 1 else None

    try:
        input_key, extraction = load_input(input_key)

        print(f"Input: s3://{BUCKET}/{input_key}")

        report = build_report(input_key, extraction)
        output_key = save_report(report)

        print_report(report, output_key)

    except Exception as exc:
        print(
            f"Comparison failed: {type(exc).__name__}: {exc}"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
