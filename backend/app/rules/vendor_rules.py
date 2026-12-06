"""BR-10 vendor label. Identical to the dataset's answer-key rule; checked 100%
on datasets/vendor_risk/vendors.csv. The label never comes from ML."""
from __future__ import annotations
from typing import Any

REASON_TEXT = {
    "DEBARRED": "Vendor appears on a debarment list",
    "GST_CANCELLED": "GST registration is cancelled",
    "COMPANY_STRUCK_OFF": "Company is struck off the register",
    "BANK_NAME_MISMATCH": "Bank account holder name does not match the legal name",
    "FRAUD_CASE_ON_RECORD": "A court case alleging cheating is on record",      # BR-11: never the word f-r-a-u-d in text
    "CERTIFICATE_NOT_FOUND_AT_ISSUER": "A claimed certificate was not found at the issuer",
    "COMPANY_UNDER_12_MONTHS": "Company registered less than 12 months ago",
    "DOMAIN_UNDER_180_DAYS": "Website/email domain is less than 180 days old",
    "FREE_WEBMAIL": "Uses a free webmail address instead of a company domain",
    "RESIDENTIAL_ADDRESS": "Registered address is residential",
    "PDF_EDITED_AFTER_SIGNING": "Bid PDF was modified after its creation/signing date",
    "PRICE_FAR_BELOW_PEERS": "Price is 35% or more below the other bids",
    "INSUFFICIENT_PUBLIC_DATA": "Not enough checks could be completed",
    "CERTIFICATE_EXPIRED": "A certificate (ISO, BIS or type test) has expired",
    "IDENTITY_CONFLICT": "Identity details conflict (GSTIN, PAN or state); see the conflicts listed",
    "ALL_CORE_CHECKS_PASSED": "All core checks passed",
}
HARD = {"DEBARRED", "GST_CANCELLED", "COMPANY_STRUCK_OFF", "BANK_NAME_MISMATCH", "FRAUD_CASE_ON_RECORD", "CERTIFICATE_NOT_FOUND_AT_ISSUER",
        "CERTIFICATE_EXPIRED"}


def vendor_label(r: dict[str, Any]) -> tuple[str, list[str]]:
    cert_missing = (r["certificates_claimed"] > 0 and r["certificates_checked"] == r["certificates_claimed"]
                    and r["certificates_verified"] < r["certificates_claimed"])
    hard_rules = [("DEBARRED", r["on_debarment_list"] == 1), ("GST_CANCELLED", r["gst_status"] == "cancelled"),
                  ("COMPANY_STRUCK_OFF", r["company_status"] == "struck_off"), ("BANK_NAME_MISMATCH", r["bank_name_mismatch"] == 1),
                  ("FRAUD_CASE_ON_RECORD", r["fraud_court_cases"] >= 1), ("CERTIFICATE_NOT_FOUND_AT_ISSUER", cert_missing),
                  ("CERTIFICATE_EXPIRED", r.get("certificates_expired", 0) >= 1)]                 # A2-01 (not in the dataset)
    soft_rules = [("COMPANY_UNDER_12_MONTHS", 0 <= r["company_age_months"] < 12), ("DOMAIN_UNDER_180_DAYS", 0 <= r["domain_age_days"] < 180),
                  ("FREE_WEBMAIL", r["email_domain_type"] == "free_webmail"), ("RESIDENTIAL_ADDRESS", r["address_type"] == "residential"),
                  ("PDF_EDITED_AFTER_SIGNING", r["pdf_metadata_edited"] == 1), ("PRICE_FAR_BELOW_PEERS", r["price_deviation_pct"] <= -35)]
    hard = [code for code, hit in hard_rules if hit]
    soft = [code for code, hit in soft_rules if hit]
    conflict = ["IDENTITY_CONFLICT"] if r.get("identity_conflicts", 0) >= 1 else []          # A2-03 (not in the dataset)
    if hard or len(soft) >= 2:
        return "HIGH_RISK", hard + soft + conflict
    if conflict:
        return "UNVERIFIED", soft + conflict
    if r["checks_completed_pct"] < 60 or (r["gst_status"] == "not_provided" and r["company_status"] == "not_provided"):
        return "UNVERIFIED", soft + ["INSUFFICIENT_PUBLIC_DATA"]
    return "VERIFIED", soft if soft else ["ALL_CORE_CHECKS_PASSED"]


# AC-07.1: the dataset's code name is translated before anything leaves the service.
OUTPUT_CODE = {"FRAUD_CASE_ON_RECORD": "CHEATING_CASE_ON_RECORD"}
REASON_TEXT["CHEATING_CASE_ON_RECORD"] = REASON_TEXT["FRAUD_CASE_ON_RECORD"]
HARD.add("CHEATING_CASE_ON_RECORD")
