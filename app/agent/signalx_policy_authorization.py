"""
SignalX Policy-Based Authorization (PBA)

Default-deny authorization for business-data operations.

IMPORTANT:
The principal must be created by a trusted backend identity provider.
Never construct it from user messages, model output, or conversation history.
"""

from datetime import datetime, timezone
import uuid


ACTIONS = {"read", "analyze", "export", "share"}

CLASSIFICATIONS = {
    "public",
    "internal",
    "confidential",
    "restricted",
}

def authorize(principal, action, classification, resource=None):
    """
    Evaluate an authorization request.

    principal must be supplied by trusted backend authentication.
    This function does not authenticate the principal itself.
    """

    decision_id = str(uuid.uuid4())

    def deny(reason):
        return {
            "decision": "DENY",
            "reason": reason,
            "decision_id": decision_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    if not isinstance(principal, dict):
        return deny("missing_principal")

    if principal.get("verified") is not True:
        return deny("identity_not_verified")

    if principal.get("identity_source") != "trusted_identity_provider":
        return deny("untrusted_identity_source")

    if not principal.get("user_id"):
        return deny("missing_user_identity")

    if action not in ACTIONS:
        return deny("unknown_action")

    if classification not in CLASSIFICATIONS:
        return deny("unknown_classification")

    # Shared general information is available to every verified account.
    # Personal documents use separate owner checks.
    # Confidential, restricted and unclassified records remain denied.
    if classification not in {"public", "internal"}:
        return deny("classification_not_available_in_shared_workspace")

    if action not in {"read", "analyze"}:
        return deny("action_not_available_in_shared_workspace")

    return {
        "decision": "ALLOW",
        "reason": "verified_user_general_access",
        "decision_id": decision_id,
        "user_id": principal["user_id"],
        "action": action,
        "classification": classification,
        "resource": resource,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
