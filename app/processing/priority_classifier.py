import re
from enum import IntEnum
from typing import Dict, Any

class PriorityLevel(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

THREAT_KEYWORDS = {
    PriorityLevel.CRITICAL: [
        r"\bbleeding\b", r"\bunconscious\b", r"\bhead injury\b", r"\bnot breathing\b",
        r"\bcardiac\b", r"\bfire\b", r"\bdrowning\b", r"\bsuffocating\b", r"\bdying\b"
    ],
    PriorityLevel.HIGH: [
        r"\btrapped\b", r"\bcollapsed\b", r"\brubble\b", r"\brising water\b",
        r"\bflood\b", r"\bbroken bone\b", r"\bfracture\b", r"\bgas leak\b"
    ],
    PriorityLevel.MEDIUM: [
        r"\bwater\b", r"\bfood\b", r"\bblanket\b", r"\bshelter\b", r"\bmedicine\b",
        r"\bsupplies\b", r"\bbattery\b", r"\bfirst aid\b"
    ]
}

def analyze_urgency(message_text: str, payload_metadata: Dict[str, Any] = None) -> Dict[str, Any]:
    text_lower = message_text.lower()
    detected_flags = []
    highest_priority = PriorityLevel.LOW

    for level in [PriorityLevel.CRITICAL, PriorityLevel.HIGH, PriorityLevel.MEDIUM]:
        for pattern in THREAT_KEYWORDS[level]:
            if re.search(pattern, text_lower):
                detected_flags.append(pattern.replace(r"\b", ""))
                if level > highest_priority:
                    highest_priority = level

    if payload_metadata and payload_metadata.get("is_sos_button", False):
        highest_priority = max(highest_priority, PriorityLevel.CRITICAL)
        detected_flags.append("manual_sos_button_triggered")

    return {
        "priority_level": highest_priority.value,
        "priority_label": highest_priority.name,
        "matched_flags": list(set(detected_flags)),
        "requires_immediate_dispatch": highest_priority >= PriorityLevel.HIGH
    }