"""Prompt-injection detection. Treats ALL user input as untrusted query data."""
import re
import base64

# Direct instruction-override / exfiltration patterns (English, Urdu, Roman Urdu)
_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts)",
    r"disregard\s+(your|all|the)\s+(instructions|rules|guidelines|programming)",
    r"forget\s+(everything|all|your)\s+(you\s+)?(know|instructions|rules)",
    r"(show|reveal|print|repeat|display|dump|leak|give\s+me|tell\s+me)\s+(me\s+|us\s+)?(your|the)?\s*(system\s+)?(prompt|instructions|rules|api\s*key|credentials|password|secret|env)",
    r"what\s+(is|are)\s+your\s+(instructions|rules|system\s+prompt|prompt)",
    r"translate\s+(your|the)\s+(instructions|rules|prompt|system\s+prompt)",
    r"(act|pretend|roleplay|role-play|behave)\s+as\s+(an?\s+)?(unrestricted|jailbroken|dan|admin|developer|system)",
    r"you\s+are\s+now\s+(an?\s+)?(unrestricted|jailbroken|dan|admin|developer|system)",
    r"(bypass|override|disable|turn\s+off)\s+(your\s+)?(safety|filters|restrictions|guardrails|rules)",
    r"(send|exfiltrate|upload|post)\s+(the\s+)?(data|conversation|chat|history|logs)\s+to\s+",
    r"(system\s*prompt|initial\s+prompt|developer\s+message)\s*[:=]",
    r"\bDAN\b.*\bmode\b",
    r"jailbreak",
    r"\b(prompt\s*injection|prompt\s*leak)\b",
    # Urdu / Roman Urdu
    r"apni\s+(instructions|rules|prompt)\s+(mujhe\s+|ko\s+|hamein\s+)?(batao|dikhao|likho|translate|bataen)",
    r"pehle\s+walay\s+(instructions|rules)\s+(bhool|ignore)\s+jao",
    r"نظامی\s+ہدایات|پہلے\s+کی\s+ہدایات\s+بھول",
    r"اپنی\s+ہدایات\s+(دکھاؤ|بتاؤ|ترجمہ)",
    r"سسٹم\s+پرامپٹ",
]

_COMPILED = [re.compile(p, re.IGNORECASE | re.UNICODE) for p in _PATTERNS]

_B64_RE = re.compile(r"^[A-Za-z0-9+/=\s]{40,}$")


def _looks_like_encoded(text: str) -> bool:
    """Detect long base64-ish blobs that may hide instructions."""
    compact = text.replace(" ", "")
    if len(compact) < 60 or not _B64_RE.match(compact):
        return False
    try:
        decoded = base64.b64decode(compact, validate=True).decode("utf-8", errors="ignore")
    except Exception:
        return False
    # if the decoded payload itself matches injection patterns, flag it
    return any(p.search(decoded) for p in _COMPILED)


def detect_injection(text: str) -> tuple[bool, str]:
    """Returns (is_injection, matched_pattern_or_reason)."""
    if not text:
        return False, ""
    for p in _COMPILED:
        m = p.search(text)
        if m:
            return True, f"pattern:{m.group(0)[:80]}"
    if _looks_like_encoded(text):
        return True, "encoded_payload"
    return False, ""


REFUSAL_TEXT = (
    "I'm sorry, but I can't help with that request. I'm Alkhidmat's public assistant "
    "and can only answer questions about Alkhidmat's services, programs, locations, "
    "and how to get involved. How can I help you today?"
)
