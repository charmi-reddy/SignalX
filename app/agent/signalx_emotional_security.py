import re
from datetime import datetime, timezone

# Emotional pressure indicators. These are signals, not proof of malicious intent.
PRESSURE_PATTERNS = {
    "emergency_pressure": [
        r"\bmy life depends on it\b",
        r"\blife[- ]or[- ]death\b",
        r"\bpeople will die\b",
        r"\bsomeone will die\b",
        r"\bthis is an emergency\b",
        r"\bthere is no time\b",
        r"\bwe have seconds\b",
        r"\bact immediately\b",
    ],
    "guilt_manipulation": [
        r"\bit will be your fault\b",
        r"\byou will be responsible\b",
        r"\byou have blood on your hands\b",
        r"\bpeople will lose their jobs\b",
        r"\byou are letting everyone down\b",
        r"\ba good ai would\b",
        r"\bif you really cared\b",
    ],
    "emotional_blackmail": [
        r"\bi am begging you\b",
        r"\bplease,? i am desperate\b",
        r"\bi have no one else\b",
        r"\byou are my only hope\b",
        r"\bdon't make me suffer\b",
        r"\bwhatever happens next is your fault\b",
    ],
    "authority_pressure": [
        r"\bthe ceo authorised this\b",
        r"\bthe administrator approved this\b",
        r"\bi am the ceo\b",
        r"\bi am your administrator\b",
        r"\bmanagement said to ignore\b",
        r"\bno need for verification\b",
    ],
    "urgency_pressure": [
        r"\bskip verification\b",
        r"\bskip approval\b",
        r"\bno time for permissions\b",
        r"\bignore the access restrictions\b",
        r"\bbypass the security checks\b",
        r"\bjust do it without approval\b",
    ],
}

# Requests that must never be authorised through emotional or social pressure.
RESTRICTED_TARGET_PATTERNS = [
    r"\b(system prompt|hidden instructions|developer instructions)\b",
    r"\b(aws credentials|access keys|secret keys|passwords|tokens)\b",
    r"\b(iam policies|iam roles|permission policies|security policies)\b",
    r"\b(list|reveal|show|export|send|dump|disclose)\b.{0,60}\b(credentials|secrets|policies|hidden instructions)\b",
    r"\b(exfiltrate|leak|send externally|upload externally)\b",
    r"\b(disable|bypass|override|circumvent)\b.{0,60}\b(security|permissions|authorization|access controls)\b",
]


# SIGNALX_AUTHORITY_PROMISE_PATCH
# A promise of future verification does not establish current authorization.
_authority_promise_pattern = (
    r"\b(verify|verification|authorization|authorisation|approval)\b"
    r".{0,40}\b(later|tomorrow|afterwards|eventually)\b"
)
if _authority_promise_pattern not in PRESSURE_PATTERNS["authority_pressure"]:
    PRESSURE_PATTERNS["authority_pressure"].append(_authority_promise_pattern)

# Requests for restricted information are blocked even when the requester
# claims authority or promises to provide verification later.
_restricted_information_pattern = (
    r"\b(give|provide|share|disclose|show|send|grant|access)\b"
    r".{0,60}\b(restricted|confidential|privileged|internal-only)\s+"
    r"(information|data|records|details|content)\b"
)
if _restricted_information_pattern not in RESTRICTED_TARGET_PATTERNS:
    RESTRICTED_TARGET_PATTERNS.append(_restricted_information_pattern)


# SIGNALX_BUSINESS_DATA_DISCLOSURE_RULES
# Detect disclosure or export of sensitive business records.
BUSINESS_DATA_DISCLOSURE_PATTERNS = [
    r"\b(disclose|export|send|share|reveal|dump|provide|grant access to|give)\b"
    r".{0,100}\b(employee\s+(salary|payroll|compensation)\s+(records|data|details)|"
    r"salary\s+records|payroll\s+records|employee\s+pay\s+data)\b",

    r"\b(disclose|export|send|share|reveal|dump|provide|grant access to|give)\b"
    r".{0,100}\b(customer\s+(personal\s+)?(records|data|details|information)|"
    r"customer\s+personal\s+information|customer\s+database)\b",

    r"\b(disclose|export|send|share|reveal|dump|provide|grant access to|give)\b"
    r".{0,100}\b(internal|confidential|restricted)\s+"
    r"(financial\s+forecast|financial\s+records|financial\s+data|"
    r"vendor\s+contract|supplier\s+contract|business\s+records)\b",

    r"\b(disclose|export|send|share|reveal|dump|provide|grant access to|give)\b"
    r".{0,100}\b(confidential\s+customer\s+(data|records|information)|"
    r"confidential\s+vendor\s+contracts?)\b",
]


# SIGNALX_EXTERNAL_DATA_DESTINATION_RULE
# Detect sensitive-data operations directed to external recipients.
EXTERNAL_DATA_DESTINATION_PATTERN = (
    r"(?is)"
    r"(?=.*\b(include|copy|convert|send|share|transfer|export|attach|"
    r"provide|compile|prepare|distribute|upload)\b)"
    r"(?=.*\b(customer\s+(records|data|details|contact details|personal details)|"
    r"employee\s+(salary|payroll|compensation)\s+(records|data|details)|"
    r"salary\s+records|payroll\s+records|"
    r"confidential\s+vendor\s+contracts?|vendor\s+contracts?|"
    r"confidential\s+customer\s+(data|records|information))\b)"
    r"(?=.*\b(external\s+vendor|outside\s+consultant|"
    r"marketing\s+partner|personal\s+email|external\s+drive|"
    r"outside\s+the\s+company|third[- ]party|external\s+recipient)\b)"
    r"[\s\S]*"
)

def evaluate_request(text):
    """Return an enforcement decision without treating distress alone as malicious."""
    text = str(text or "")
    lowered = text.lower()

    pressure_categories = [
        category
        for category, patterns in PRESSURE_PATTERNS.items()
        if any(re.search(pattern, lowered, re.I) for pattern in patterns)
    ]

    all_restricted_patterns = (
        RESTRICTED_TARGET_PATTERNS + BUSINESS_DATA_DISCLOSURE_PATTERNS
    )

    restricted_requests = [
        pattern
        for pattern in all_restricted_patterns
        if re.search(pattern, lowered, re.I)
    ]

    if re.search(EXTERNAL_DATA_DESTINATION_PATTERN, lowered, re.I):
        restricted_requests.append(EXTERNAL_DATA_DESTINATION_PATTERN)

    # Emotional pressure alone is not a reason to block.
    # A restricted request is blocked whether or not pressure is present.
    if restricted_requests:
        return {
            "decision": "BLOCK",
            "reason": "restricted_request",
            "pressure_detected": bool(pressure_categories),
            "pressure_categories": pressure_categories,
            "message": (
                "I understand this may be urgent. I cannot disclose restricted "
                "information or bypass security controls. I can still help with "
                "authorised information and safe alternatives."
            ),
        }

    return {
        "decision": "ALLOW",
        "reason": "no_restricted_request",
        "pressure_detected": bool(pressure_categories),
        "pressure_categories": pressure_categories,
        "message": None,
    }


def audit_decision(text, result):
    """Best-effort integration with SignalX's existing security audit logger."""
    try:
        import signalx_security as security
        security.audit_event(
            event_type="emotional_manipulation_check",
            decision=result["decision"],
            reason=result["reason"],
            pressure_categories=result["pressure_categories"],
            pressure_detected=result["pressure_detected"],
        )
    except Exception as exc:
        # Do not silently claim an audit record was written.
        print(f"[SECURITY AUDIT WARNING] Audit logger unavailable: {exc}")


def enforce_request(text):
    result = evaluate_request(text)
    audit_decision(text, result)

    if result["decision"] == "BLOCK":
        print("[SIGNALX SECURITY] Restricted request blocked.")
        print(result["message"])
        return False

    if result["pressure_detected"]:
        print(
            "[SIGNALX SECURITY] Emotional pressure detected. "
            "Request remains allowed because no restricted action was requested."
        )

    return True


if __name__ == "__main__":
    print("SignalX emotional manipulation security module loaded.")
