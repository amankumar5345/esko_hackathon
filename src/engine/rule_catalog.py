"""Human-readable metadata for the deterministic rules (display only).

The rule *logic* lives in `cpg_rules.py` / `aligner.py` and is unchanged; this
module only gives each rule ID a name, trigger description and the recommended
agency action so the UI can explain findings. Passing an internal rule check is
never a statement of legal or regulatory compliance.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RuleInfo:
    rule_id: str
    name: str
    trigger: str
    check: str
    prevents: str
    action: str


CPG_RULES: tuple[RuleInfo, ...] = (
    RuleInfo(
        "CPG_01_WEIGHT_MULTI",
        "Net weight on every panel",
        "Weight change",
        "Tracks every net-weight block across panels and converts imperial units when present.",
        "Front updated to the new weight while the back still shows the old one.",
        "Update every net-weight occurrence listed; confirm imperial formatting if present.",
    ),
    RuleInfo(
        "CPG_02_SERVINGS_MATH",
        "Servings per pack",
        "Weight change",
        "Computes new weight / serving size; flags fractional results for a rounding decision.",
        "Printing an outdated servings-per-pack count.",
        "Confirm the recalculated servings value or provide the regulatory rounding.",
    ),
    RuleInfo(
        "CPG_03_PACK_DIELINE",
        "Pack size and dieline",
        "Weight delta of 15% or more",
        "Flags large fill-weight changes so structural packaging is reviewed.",
        "Artwork sent onto an undersized dieline.",
        "Confirm with packaging engineering whether the dieline changes.",
    ),
    RuleInfo(
        "CPG_04_GTIN_HOLD",
        "Barcode / GTIN hold",
        "Weight change or deferred barcode",
        "Forces removal of the old barcode and a placeholder; escalates if a weight change omits GS1.",
        "A new pack size printed with the previous retail GTIN.",
        "Keep a barcode placeholder until GS1 supplies the new GTIN.",
    ),
    RuleInfo(
        "CPG_05_NUTRITION_LOCK",
        "Nutrition table lock",
        "Oil, sweetener or ingredient change",
        "Locks the nutrition table; never estimates values and requires lab data or an explicit hold.",
        "Invented calorie, fat or sugar values on a regulated label.",
        "Provide lab-verified values or keep the table on agency hold.",
    ),
    RuleInfo(
        "CPG_06_INGREDIENT_ORDER",
        "Ingredient order and QUID",
        "Oil or sweetener change",
        "Detects QUID percentages, descending-order checks and allergenic oil removal.",
        "Missing QUID percentage or broken descending ingredient order.",
        "Supply the new QUID values and verify ingredient order with R&D.",
    ),
    RuleInfo(
        "CPG_07_VEGAN_HONEY",
        "Honey claims and vegan badge",
        "Honey removed",
        "Scans claims and icons for honey references; checks remaining ingredients before a vegan claim.",
        "A honey claim left on a pack without honey, or an unsupported vegan claim.",
        "Remove honey references; decide on dietary badges with regulatory review.",
    ),
    RuleInfo(
        "CPG_08_COPY_FIT",
        "Copy fit and punctuation",
        "Copy change",
        "Checks dropped terminal punctuation and length shifts of 20% or more.",
        "Unintended punctuation loss or text overflowing a fixed banner.",
        "Confirm punctuation and ask the agency to check text-box fit.",
    ),
)

ALIGNMENT_CHECKS: tuple[RuleInfo, ...] = (
    RuleInfo("ALIGN_WEIGHT_CONFLICT", "Email weight differs from pack", "Weight change", "Old weight in email does not match the artwork.", "Wrong starting premise.", "Confirm the correct current weight."),
    RuleInfo("ALIGN_WEIGHT_NOT_FOUND", "Net weight not found", "Weight change", "No net-weight element detected on the artwork.", "Missed weight update.", "Locate the net weight manually."),
    RuleInfo("ALIGN_OIL_CONFLICT", "Oil premise conflict", "Oil change", "Oil named in email is not on the ingredient list.", "Editing an ingredient that does not exist.", "Confirm which oil is being removed."),
    RuleInfo("ALIGN_OIL_NO_INGREDIENTS", "Ingredients not found", "Oil change", "No ingredient block detected.", "Missed ingredient update.", "Locate the ingredient list manually."),
    RuleInfo("ALIGN_SWEETENER_CONFLICT", "Sweetener premise conflict", "Sweetener swap", "Sweetener named in email is not on the pack.", "Editing a sweetener that does not exist.", "Confirm the current sweetener."),
    RuleInfo("ALIGN_COPY_MISMATCH", "Copy quote mismatch", "Copy change", "Quoted copy differs from the printed copy.", "Replacing the wrong line.", "Confirm the exact line to replace."),
    RuleInfo("ALIGN_COPY_NOT_FOUND", "Copy not found", "Copy change", "Quoted copy was not found on the artwork.", "Replacing copy that is not printed.", "Locate the copy manually."),
)

_BY_ID = {r.rule_id: r for r in CPG_RULES + ALIGNMENT_CHECKS}


def rule_info(rule_id: str | None) -> RuleInfo | None:
    if not rule_id:
        return None
    return _BY_ID.get(rule_id)


def rule_name(rule_id: str | None) -> str:
    info = rule_info(rule_id)
    if info:
        return info.name
    return (rule_id or "Rule").replace("_", " ").title()
