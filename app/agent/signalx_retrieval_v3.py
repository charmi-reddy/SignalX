import boto3
import json
import re
import math
from collections import Counter, defaultdict

BUCKET = "signalx-dataset-2026"
REGION = "ap-southeast-2"

CHUNKS_KEY = "processed/chunks_v2.jsonl"
PROFILES_KEY = "processed/document_profiles.jsonl"
SAMPLE_CHUNKS_KEY = "processed/sample_workspace/chunks.jsonl"
SAMPLE_PROFILES_KEY = "processed/sample_workspace/document_profiles.jsonl"
SOURCE_PREFIX = "spreadsheet-bench-v2-modified/sources/"

TOP_K = 8
MAX_CHUNKS_PER_SOURCE = 2

STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be",
    "to", "of", "in", "on", "for", "and", "or", "with",
    "what", "which", "when", "where", "who", "how",
    "does", "do", "did", "has", "have", "had", "from",
    "by", "at", "as", "it", "this", "that", "these",
    "those", "their", "there", "its", "if", "than",
    "then", "into", "about", "across", "between",
    "compare", "comparison", "versus", "vs", "difference",
    "differences", "among", "please", "show", "find",
    "tell", "give", "list", "explain", "identify",
    "information", "details", "document", "documents"
}

LEGAL_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation",
    "company", "co", "limited", "ltd", "llc", "plc",
    "lp", "llp", "group", "holdings"
}

GENERIC_ENTITIES = {
    "company", "corp", "co", "inc", "corporation",
    "limited", "ltd", "llc", "plc", "group",
    "public", "private", "institution"
}

TOPIC_KEYWORDS = {
    "bond_accounting": {
        "bond", "bonds", "coupon", "maturity", "face value",
        "face", "amortization", "amortisation", "yield",
        "interest expense", "carrying value", "debt issuance",
        "discount rate", "premium"
    },
    "financial_forecast": {
        "forecast", "projection", "budget", "revenue forecast",
        "financial model", "cash flow forecast", "profit forecast",
        "income statement", "balance sheet", "working capital",
        "financial performance"
    },
    "sales": {
        "sales", "revenue", "customer", "customers", "product sales",
        "sales growth", "market share", "units sold"
    },
    "operations": {
        "operations", "production", "inventory", "capacity",
        "supply chain", "manufacturing", "logistics"
    },
    "legal": {
        "legal", "contract", "agreement", "liability",
        "litigation", "compliance", "clause", "obligation"
    },
    "vendor_management": {
        "vendor", "supplier", "procurement", "purchase order",
        "delivery", "service level", "vendor management"
    }
}

s3 = boto3.client("s3", region_name=REGION)

profiles = {}
chunks_by_source = defaultdict(list)
document_frequency = Counter()
total_chunks = 0
average_length = 0.0


def tokenize(text):
    words = re.findall(r"[a-zA-Z0-9]+", str(text).lower())
    return [
        word for word in words
        if word not in STOPWORDS and len(word) > 1
    ]


def entity_tokens(name):
    words = re.findall(r"[a-zA-Z0-9]+", str(name).lower())
    return {
        word for word in words
        if len(word) > 1
        and word not in LEGAL_SUFFIXES
        and word not in GENERIC_ENTITIES
        and word not in STOPWORDS
    }


def read_jsonl(key):
    response = s3.get_object(Bucket=BUCKET, Key=key)
    try:
        for line_number, line in enumerate(
            response["Body"].iter_lines(), start=1
        ):
            if not line:
                continue
            try:
                record = json.loads(line)
            except Exception as exc:
                raise RuntimeError(
                    f"Invalid JSON in {key}, line {line_number}: {exc}"
                ) from exc

            if not isinstance(record, dict):
                raise RuntimeError(
                    f"Expected JSON object in {key}, line {line_number}"
                )

            yield line_number, record
    finally:
        response["Body"].close()


def load_profiles(allowed_sources=None, key=None):
    print("Loading document profiles...")
    count = 0

    for line_number, profile in read_jsonl(key or PROFILES_KEY):
        required = {
            "source", "file_type", "chunk_count",
            "entity_candidates", "topic_scores",
            "primary_topic", "evidence"
        }

        if not required.issubset(profile):
            raise RuntimeError(
                f"Missing profile fields at line {line_number}"
            )

        source = profile["source"]

        if allowed_sources is not None and source not in allowed_sources:
            continue

        if not source.startswith(SOURCE_PREFIX):
            raise RuntimeError(f"Unauthorised profile: {source}")

        if source in profiles:
            raise RuntimeError(f"Duplicate profile: {source}")

        profiles[source] = profile
        count += 1

    if allowed_sources is None and count != 171:
        raise RuntimeError(f"Expected 171 profiles, found {count}")
    if allowed_sources is not None and set(profiles) != set(allowed_sources):
        missing = sorted(set(allowed_sources) - set(profiles))
        raise RuntimeError(f"Approved sample profiles missing: {missing}")

    print(f"Profiles loaded: {count}")


def load_chunks(key=None):
    global total_chunks, average_length

    print("Loading evidence chunks...")
    total_length = 0

    for line_number, chunk in read_jsonl(key or CHUNKS_KEY):
        required = {"source", "file_type", "location", "content"}

        if not required.issubset(chunk):
            raise RuntimeError(
                f"Missing chunk fields at line {line_number}"
            )

        source = chunk["source"]

        # Ignore all documents outside the already-filtered profile set.
        if source not in profiles:
            continue

        if not source.startswith(SOURCE_PREFIX):
            raise RuntimeError(f"Unauthorised chunk: {source}")

        if source not in profiles:
            raise RuntimeError(
                f"No matching profile for chunk source: {source}"
            )

        content = chunk["content"]

        if not isinstance(content, str) or not content.strip():
            raise RuntimeError(
                f"Empty content at chunk line {line_number}"
            )

        tokens = tokenize(content)
        if not tokens:
            continue

        frequencies = Counter(tokens)

        chunks_by_source[source].append({
            "source": source,
            "file_type": chunk["file_type"],
            "location": chunk["location"],
            "content": content,
            "frequencies": frequencies,
            "length": len(tokens)
        })

        total_chunks += 1
        total_length += len(tokens)

        for term in frequencies:
            document_frequency[term] += 1

    if total_chunks == 0:
        raise RuntimeError("No searchable chunks loaded")

    average_length = total_length / total_chunks

    if len(chunks_by_source) != len(profiles):
        raise RuntimeError(
            "Not every document profile has searchable chunks"
        )

    print(f"Chunks loaded: {total_chunks}")
    print(f"Documents with chunks: {len(chunks_by_source)}")
    print(f"Unique terms: {len(document_frequency)}")
    print(f"Average chunk length: {average_length:.1f}")
    print("Index ready.\n")


def detect_topic(query):
    query_lower = query.lower()
    query_tokens = set(tokenize(query))
    scores = Counter()

    for topic, keywords in TOPIC_KEYWORDS.items():
        for keyword in keywords:
            if " " in keyword:
                if keyword in query_lower:
                    scores[topic] += 2
            elif keyword in query_tokens:
                scores[topic] += 1

    if not scores:
        return None, {}

    best_topic, best_score = scores.most_common(1)[0]
    return best_topic, dict(scores)


def detect_entities(query):
    query_tokens = set(tokenize(query))
    matched = {}

    for profile in profiles.values():
        for candidate in profile.get("entity_candidates", []):
            if not isinstance(candidate, str):
                continue

            key = frozenset(entity_tokens(candidate))

            if not key:
                continue

            # A profile entity is matched only when all its
            # distinctive tokens appear in the query.
            if key.issubset(query_tokens):
                if key not in matched:
                    matched[key] = candidate

    return matched


def sources_for_entity(entity_key):
    matches = set()

    for source, profile in profiles.items():
        for candidate in profile.get("entity_candidates", []):
            candidate_key = frozenset(entity_tokens(candidate))

            if candidate_key and candidate_key == entity_key:
                matches.add(source)

    return matches


def bm25_score(chunk, query_counts):
    score = 0.0
    matched_terms = 0

    for term, query_frequency in query_counts.items():
        tf = chunk["frequencies"].get(term, 0)

        if tf == 0:
            continue

        matched_terms += 1
        df = document_frequency[term]

        idf = math.log(
            1 + (total_chunks - df + 0.5) / (df + 0.5)
        )

        k1 = 1.5
        b = 0.75

        denominator = tf + k1 * (
            1 - b + b * chunk["length"] /
            max(average_length, 1)
        )

        score += (
            idf * tf * (k1 + 1) / denominator
        ) * query_frequency

    coverage = matched_terms / max(len(query_counts), 1)
    return score, coverage


def rank_chunks(sources, query_counts, topic):
    results = []

    for source in sources:
        profile = profiles[source]
        profile_topic = profile.get("primary_topic")

        # If a topic was identified, do not mix in documents
        # classified under a different primary topic.
        if topic and profile_topic != topic:
            continue

        for chunk in chunks_by_source[source]:
            score, coverage = bm25_score(chunk, query_counts)

            if score <= 0:
                continue

            score *= 0.7 + (0.3 * coverage)

            results.append({
                "score": score,
                "coverage": coverage,
                "chunk": chunk,
                "topic": profile_topic
            })

    results.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    grouped = defaultdict(list)

    for result in results:
        source = result["chunk"]["source"]

        if len(grouped[source]) < MAX_CHUNKS_PER_SOURCE:
            grouped[source].append(result)

    final_results = [
        item
        for source_results in grouped.values()
        for item in source_results
    ]

    final_results.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return final_results


def print_results(results, heading):
    print(f"\n{heading}")
    print("=" * 75)

    if not results:
        print("No matching evidence found.")
        return

    for rank, result in enumerate(results[:TOP_K], start=1):
        chunk = result["chunk"]
        profile = profiles[chunk["source"]]

        print(f"\n[{rank}] Score: {result['score']:.4f}")
        print(f"Coverage: {result['coverage']:.2%}")
        print(f"Source: {chunk['source']}")
        print(f"Type: {chunk['file_type']}")
        print(f"Location: {chunk['location']}")
        print(f"Primary topic: {profile.get('primary_topic')}")
        print("-" * 75)

        content = chunk["content"]
        print(
            content[:1400] + "... [truncated]"
            if len(content) > 1400 else content
        )
        print("=" * 75)


def search(query):
    query_counts = Counter(tokenize(query))

    if not query_counts:
        print("Please enter a searchable question.")
        return

    topic, topic_scores = detect_topic(query)
    entities = detect_entities(query)

    print(f"\nQuery: {query}")
    print(f"Detected topic: {topic or 'Not classified'}")
    print(f"Topic signals: {topic_scores}")

    if entities:
        print(
            "Matched entities: "
            + ", ".join(entities.values())
        )

        # Retrieve each matched entity independently.
        for entity_key, entity_name in entities.items():
            entity_sources = sources_for_entity(entity_key)

            if topic:
                matching_sources = {
                    source for source in entity_sources
                    if profiles[source].get("primary_topic") == topic
                }
            else:
                matching_sources = entity_sources

            print(
                f"\nENTITY: {entity_name} | "
                f"Matching documents: {len(matching_sources)}"
            )

            if not matching_sources:
                print(
                    "No documents matched this entity and topic. "
                    "No substitute evidence will be used."
                )
                continue

            results = rank_chunks(
                matching_sources,
                query_counts,
                topic
            )

            print_results(results, f"Evidence for {entity_name}")

        return

    # General topic search, without an identified company.
    if topic:
        candidate_sources = {
            source for source, profile in profiles.items()
            if profile.get("primary_topic") == topic
        }

        print(f"Documents in topic: {len(candidate_sources)}")

        results = rank_chunks(
            candidate_sources,
            query_counts,
            topic
        )
    else:
        print("No known entity or topic detected.")
        print("Searching all authorised documents.")

        results = rank_chunks(
            set(profiles.keys()),
            query_counts,
            None
        )

    print_results(results, "General evidence results")


def main():
    load_profiles()
    load_chunks()

    print("SignalX Retrieval V3")
    print("Type 'exit' to close.")

    while True:
        query = input("\nSignalX search: ").strip()

        if query.lower() in {"exit", "quit"}:
            print("Closing retrieval session.")
            break

        if query:
            try:
                search(query)
            except Exception as exc:
                print(f"Search failed: {exc}")


if __name__ == "__main__":
    main()
