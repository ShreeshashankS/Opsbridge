"""Intent-to-priority and intent-to-team recommendation rules.

This module is deliberately standalone: it imports nothing from the API so the
same file can be copied into both the API image and the worker image. Callers
convert the returned strings into their own enum types.

The rules are data, not logic, so a support lead can review and change them
without reading code. Anything not listed falls back to the keyword scan and
then to the defaults at the bottom of the file.
"""

from __future__ import annotations

import re

# --- Priority by intent -------------------------------------------------------
# Only intents that should not sit in the default queue are listed. Everything
# else falls through to DEFAULT_PRIORITY.
INTENT_PRIORITY: dict[str, str] = {
    # Money is missing, or the account is actively exposed.
    "compromised_card": "urgent",
    "lost_or_stolen_card": "urgent",
    "lost_or_stolen_phone": "urgent",
    "card_swallowed": "urgent",
    "failed_transfer": "urgent",
    "transfer_not_received_by_recipient": "urgent",
    "cash_withdrawal_not_recognised": "urgent",
    "direct_debit_payment_not_recognised": "urgent",
    "transaction_charged_twice": "urgent",
    "card_payment_wrong_exchange_rate": "urgent",
    # A payment or cash access is blocked right now.
    "declined_card_payment": "high",
    "declined_transfer": "high",
    "declined_cash_withdrawal": "high",
    "card_not_working": "high",
    "virtual_card_not_working": "high",
    "contactless_not_working": "high",
    "pending_transfer": "high",
    "pending_card_payment": "high",
    "passcode_forgotten": "high",
    "top_up_failed": "high",
    "balance_not_updated_after_bank_transfer": "high",
    "balance_not_updated_after_cheque_or_cash_deposit": "high",
    "unable_to_verify_identity": "high",
    # Informational. Answerable without urgency.
    "age_limit": "low",
    "atm_support": "low",
    "country_support": "low",
    "fiat_currency_support": "low",
    "exchange_rate": "low",
    "card_delivery_estimate": "low",
    "card_about_to_expire": "low",
    "disposable_card_limits": "low",
    "top_up_limits": "low",
    "transfer_timing": "low",
    "why_verify_identity": "low",
    "visa_or_mastercard": "low",
}

DEFAULT_PRIORITY = "medium"

# --- Escalation keywords ------------------------------------------------------
# Applied on top of the intent mapping. These can only raise a priority, never
# lower it, so a model that confidently predicts a harmless intent cannot bury a
# message that says "my card was stolen".
ESCALATION_KEYWORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), priority)
    for pattern, priority in [
        (r"\b(fraud|stolen|hacked|unauthori[sz]ed|compromised|scam)\b", "urgent"),
        (r"\b(emergency|urgent|immediately|asap)\b", "high"),
        (r"\b(blocked|locked out|can'?t access|cannot access)\b", "high"),
        (r"\b(charged twice|double charged|money missing|missing funds)\b", "urgent"),
        (r"\b(dispute|chargeback)\b", "high"),
    ]
)

# --- Team by intent -----------------------------------------------------------
INTENT_TEAM: dict[str, str] = {
    "activate_my_card": "card-services",
    "apple_pay_or_google_pay": "card-services",
    "card_about_to_expire": "card-services",
    "card_acceptance": "card-services",
    "card_arrival": "card-services",
    "card_delivery_estimate": "card-services",
    "card_linking": "card-services",
    "card_not_working": "card-services",
    "card_payment_fee_charged": "card-services",
    "card_payment_wrong_exchange_rate": "card-services",
    "card_swallowed": "card-services",
    "contactless_not_working": "card-services",
    "disposable_card_limits": "card-services",
    "get_disposable_virtual_card": "card-services",
    "get_physical_card": "card-services",
    "getting_spare_card": "card-services",
    "order_physical_card": "card-services",
    "virtual_card_not_working": "card-services",
    "visa_or_mastercard": "card-services",
    "change_pin": "card-services",
    "passcode_forgotten": "card-services",
    "compromised_card": "fraud-and-security",
    "lost_or_stolen_card": "fraud-and-security",
    "lost_or_stolen_phone": "fraud-and-security",
    "unable_to_verify_identity": "fraud-and-security",
    "verify_my_identity": "fraud-and-security",
    "verify_source_of_funds": "fraud-and-security",
    "why_verify_identity": "fraud-and-security",
    "cancel_transfer": "payments",
    "declined_transfer": "payments",
    "failed_transfer": "payments",
    "pending_transfer": "payments",
    "receiving_money": "payments",
    "refund_not_showing_up": "payments",
    "request_refund": "payments",
    "transfer_fee_charged": "payments",
    "transfer_into_account": "payments",
    "transfer_not_received_by_recipient": "payments",
    "transfer_timing": "payments",
    "direct_debit_payment_not_recognised": "payments",
    "declined_card_payment": "payments",
    "pending_card_payment": "payments",
    "transaction_charged_twice": "payments",
    "beneficiary_not_allowed": "payments",
    "automatic_top_up": "top-ups",
    "top_up_by_bank_transfer_charge": "top-ups",
    "top_up_failed": "top-ups",
    "top_up_limits": "top-ups",
    "top_up_reverted": "top-ups",
    "topping_up_by_card": "top-ups",
    "verify_top_up": "top-ups",
    "cash_withdrawal_charge": "cash-and-atm",
    "cash_withdrawal_not_recognised": "cash-and-atm",
    "declined_cash_withdrawal": "cash-and-atm",
    "wrong_amount_of_cash_received": "cash-and-atm",
    "wrong_exchange_rate_for_cash_withdrawal": "cash-and-atm",
    "atm_support": "cash-and-atm",
    "getting_via_cash": "cash-and-atm",
    "edit_personal_details": "account-services",
    "terminate_account": "account-services",
    "age_limit": "account-services",
    "exchange_charge": "account-services",
    "exchange_rate": "account-services",
    "exchange_via_app": "account-services",
    "extra_charge_on_statement": "account-services",
    "country_support": "account-services",
    "fiat_currency_support": "account-services",
}

DEFAULT_TEAM = "general"

_PRIORITY_ORDER = ["low", "medium", "high", "urgent"]


def _raise_to(current: str, floor: str) -> str:
    """Return whichever priority is higher, never downgrading."""
    try:
        if _PRIORITY_ORDER.index(floor) > _PRIORITY_ORDER.index(current):
            return floor
    except ValueError:
        return current
    return current


def recommend_priority(intent: str | None, text: str = "") -> str:
    """Recommended priority for a ticket.

    Starts from the intent mapping, then applies keyword escalation. Keywords
    win over a confident intent prediction because they are direct evidence of
    what the customer is actually asking for.
    """
    base = INTENT_PRIORITY.get(intent or "", DEFAULT_PRIORITY)

    escalated = base
    for pattern, floor in ESCALATION_KEYWORDS:
        if pattern.search(text):
            escalated = _raise_to(escalated, floor)

    return escalated


def recommend_team(intent: str | None) -> str:
    return INTENT_TEAM.get(intent or "", DEFAULT_TEAM)


def explain(intent: str | None, text: str = "") -> dict[str, str]:
    """Return the recommendation plus the reason, for the audit trail."""
    mapped = INTENT_PRIORITY.get(intent or "")
    base = mapped or DEFAULT_PRIORITY
    final = recommend_priority(intent, text)

    matched = [p.pattern for p, _ in ESCALATION_KEYWORDS if p.search(text)]

    return {
        "intent": intent or "",
        "priority": final,
        "source": "keyword_escalation" if matched else ("intent_mapping" if mapped else "default"),
        "detail": (
            f"escalated from {base} by keyword(s): {', '.join(matched)}"
            if matched
            else f"intent mapped to {base}"
        ),
        "team": recommend_team(intent),
    }
