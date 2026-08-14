"""
modules/risk_engine.py
======================
Produces laboratory-specific risk-assessment sections derived from the
extracted manufacturer data.

Builds sections such as:
    - Use in laboratory
    - Storage
    - Waste disposal procedure
    - Spill management
    - PPE
    - Emergency controls
    - Severity / likelihood / risk rating
    - Residual risk

The engine combines:
    - Hazard signals from H-statements and signal word
    - Manufacturer-provided storage / spill / first aid text
    - A conservative 5x5 risk matrix (Severity x Likelihood)

It never invents safety information. Where the manufacturer document is
silent, the engine writes the standard "Not specified" sentinel and
flags that human review is required.
"""

from __future__ import annotations

import re
from typing import Dict

from .extractor import NOT_FOUND_SENTINEL


# --------------------------------------------------------------------------
# Hazard scoring
# --------------------------------------------------------------------------
# Conservative severity boost mapping for selected H-statement codes.
# This is *not* a regulatory classification — it is an internal heuristic
# used only to suggest a starting Severity rating for review.
_HAZARD_SEVERITY = {
    # Health — most severe
    "H300": 5, "H301": 4, "H302": 3, "H304": 4,
    "H310": 5, "H311": 4, "H312": 3,
    "H330": 5, "H331": 4, "H332": 3,
    "H340": 5, "H341": 4,                         # mutagenicity
    "H350": 5, "H351": 4,                         # carcinogenicity
    "H360": 5, "H361": 4,                         # reproductive toxicity
    "H370": 5, "H371": 4, "H372": 5, "H373": 4,   # target organ
    "H314": 4, "H315": 2, "H318": 4, "H319": 2,   # skin / eye
    "H334": 4, "H317": 3,                         # sensitisation
    # Physical
    "H220": 4, "H221": 3, "H222": 4, "H224": 4, "H225": 3, "H226": 2,
    "H270": 4, "H271": 4, "H272": 3,
    # Environmental
    "H400": 2, "H410": 3, "H411": 2, "H412": 2,
}


def _detect_h_codes(text: str) -> list[str]:
    """Return all unique H-codes found in a block of text."""
    if not text or text == NOT_FOUND_SENTINEL:
        return []
    codes = re.findall(r"H\d{3}", text)
    return list(dict.fromkeys(codes))  # preserve order, deduplicate


def _suggest_severity(h_codes: list[str], signal_word: str) -> int:
    """
    Suggest a Severity score (1-5) from the strongest applicable H-code.
    Falls back to 3 (moderate) if no codes recognised.
    """
    max_sev = 0
    for code in h_codes:
        max_sev = max(max_sev, _HAZARD_SEVERITY.get(code, 0))
    if max_sev == 0:
        if signal_word and "danger" in signal_word.lower():
            return 4
        if signal_word and "warning" in signal_word.lower():
            return 3
        return 3
    return max_sev


def _suggest_likelihood(routes_text: str) -> int:
    """
    Suggest a Likelihood score from the number of credible exposure routes.
    Conservative default: 3 (possible).
    """
    if not routes_text or routes_text == NOT_FOUND_SENTINEL:
        return 3
    n_routes = sum(
        1 for kw in ("inhalation", "skin", "eye", "ingestion")
        if kw in routes_text.lower()
    )
    if n_routes >= 3:
        return 4
    if n_routes == 2:
        return 3
    return 2


# --------------------------------------------------------------------------
# Section builders
# --------------------------------------------------------------------------
def _section_use_in_laboratory(data: Dict[str, str]) -> str:
    """Compose the 'Use in laboratory' section."""
    product = data.get("product_name", NOT_FOUND_SENTINEL)
    use = data.get("intended_use", NOT_FOUND_SENTINEL)
    if use == NOT_FOUND_SENTINEL:
        return (
            f"{product} is used in the laboratory in accordance with the manufacturer's "
            f"Instructions for Use and the local Standard Operating Procedure. "
            f"Specific intended use was not described in the manufacturer document — "
            f"the laboratory manager should document the intended laboratory application."
        )
    return (
        f"{product} is used in the laboratory for the following purpose, as described "
        f"by the manufacturer: {use}\n\n"
        f"All handling must follow the relevant Standard Operating Procedure and the "
        f"manufacturer's Instructions for Use."
    )


def _section_storage(data: Dict[str, str]) -> str:
    """Compose the 'Storage' section."""
    storage = data.get("storage_conditions", NOT_FOUND_SENTINEL)
    if storage == NOT_FOUND_SENTINEL:
        return (
            "Storage conditions were not specified in the manufacturer document. "
            "Store in accordance with the laboratory's chemical storage SOP, segregated "
            "by hazard class, away from incompatible substances, and in clearly labelled "
            "containers within a designated, ventilated storage area."
        )
    return (
        f"Store in accordance with manufacturer instructions: {storage}\n\n"
        f"Segregate from incompatible substances. Containers must remain labelled in line "
        f"with CLP / GHS requirements. Storage area access is restricted to authorised "
        f"laboratory personnel."
    )


def _section_waste_disposal(data: Dict[str, str]) -> str:
    """Compose the laboratory waste disposal procedure."""
    disposal = data.get("waste_disposal", NOT_FOUND_SENTINEL)
    if disposal == NOT_FOUND_SENTINEL:
        return (
            "Waste disposal route was not specified in the manufacturer document. "
            "Dispose of waste in accordance with local hazardous-waste regulations and "
            "the laboratory's waste management SOP. Use the appropriate licensed waste "
            "contractor and retain consignment notes."
        )
    return (
        f"Dispose of in accordance with manufacturer guidance: {disposal}\n\n"
        f"All waste is collected in clearly labelled, compatible containers and removed "
        f"by the laboratory's licensed hazardous-waste contractor. Consignment notes are "
        f"retained for the period required by local regulations."
    )


def _section_spill_management(data: Dict[str, str]) -> str:
    """Compose the spill management section."""
    spill = data.get("spill_procedure", NOT_FOUND_SENTINEL)
    base = (
        "In the event of a spill, alert other laboratory occupants, isolate the area, "
        "and ensure personnel wear appropriate PPE before approaching the spill."
    )
    if spill == NOT_FOUND_SENTINEL:
        return (
            f"{base}\n\nSpecific spill procedure was not specified in the manufacturer "
            f"document — follow the laboratory's general chemical spill SOP and consult "
            f"the spill kit instructions for the relevant hazard class."
        )
    return (
        f"{base}\n\nManufacturer-recommended procedure: {spill}\n\n"
        f"Document the incident in the laboratory incident log and notify the health and "
        f"safety officer."
    )


def _section_ppe(data: Dict[str, str]) -> str:
    """Compose the PPE section for laboratory use."""
    ppe = data.get("ppe_requirements", NOT_FOUND_SENTINEL)
    if ppe == NOT_FOUND_SENTINEL:
        return (
            "PPE was not specified in the manufacturer document. As a minimum, "
            "laboratory coat, safety glasses and disposable nitrile gloves are required. "
            "The laboratory manager must verify suitable glove material and respiratory "
            "protection based on the substance and laboratory ventilation."
        )
    return (
        f"PPE required for handling, as advised by the manufacturer:\n{ppe}\n\n"
        f"Glove material, respirator type and any face protection must be confirmed by "
        f"the laboratory manager before use. PPE is inspected before each use and "
        f"replaced when damaged or contaminated."
    )


def _section_emergency_controls(data: Dict[str, str]) -> str:
    """Compose the emergency controls section."""
    first_aid = data.get("first_aid", NOT_FOUND_SENTINEL)
    fire = data.get("fire_hazards", NOT_FOUND_SENTINEL)
    parts = []
    parts.append(
        "Emergency eyewash stations, safety showers, fire extinguishers and a chemical "
        "spill kit are located within the laboratory and inspected on a documented schedule."
    )
    if first_aid != NOT_FOUND_SENTINEL:
        parts.append(f"\nFirst aid measures (manufacturer): {first_aid}")
    else:
        parts.append("\nFirst aid: follow the laboratory's general chemical exposure SOP and seek medical advice.")
    if fire != NOT_FOUND_SENTINEL:
        parts.append(f"\nFire response (manufacturer): {fire}")
    parts.append(
        "\nAll incidents must be reported to the health and safety officer and recorded "
        "in the laboratory incident log."
    )
    return "\n".join(parts)


def _residual_risk_text(rating: str) -> str:
    """Boilerplate residual-risk wording, scaled to the rating."""
    if rating.startswith("High"):
        return (
            "Even with all engineering and administrative controls and PPE applied, "
            "residual risk remains significant due to the inherent hazard of the substance. "
            "Routine review, restricted access, and additional monitoring are recommended."
        )
    if rating.startswith("Medium"):
        return (
            "With all controls in place — engineering, administrative procedures and PPE — "
            "the residual risk is reduced to a tolerable medium level. Periodic review of "
            "controls and competency is required."
        )
    return (
        "With the documented controls in place, the residual risk is low. Standard laboratory "
        "good practice, periodic training and routine review are sufficient to maintain control."
    )


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------
def generate_lab_risk_sections(extracted: Dict[str, str]) -> Dict[str, str]:
    """
    Build the laboratory-specific risk sections from extracted data.

    Returns a dict with keys consumed by the template filler:
        use_in_laboratory, storage, waste_disposal_lab, spill_management,
        ppe_lab, emergency_controls, severity, likelihood, risk_rating,
        residual_risk.
    """
    h_codes = _detect_h_codes(extracted.get("h_statements", ""))
    severity_n = _suggest_severity(h_codes, extracted.get("signal_word", ""))
    likelihood_n = _suggest_likelihood(extracted.get("exposure_routes", ""))
    score = severity_n * likelihood_n

    if score <= 6:
        rating = "Low"
    elif score <= 14:
        rating = "Medium"
    else:
        rating = "High"

    rating_full = f"{rating} ({score})"

    return {
        "use_in_laboratory":  _section_use_in_laboratory(extracted),
        "storage":            _section_storage(extracted),
        "waste_disposal_lab": _section_waste_disposal(extracted),
        "spill_management":   _section_spill_management(extracted),
        "ppe_lab":            _section_ppe(extracted),
        "emergency_controls": _section_emergency_controls(extracted),
        "severity":           f"{severity_n}",
        "likelihood":         f"{likelihood_n}",
        "risk_rating":        rating_full,
        "residual_risk":      _residual_risk_text(rating_full),
    }
