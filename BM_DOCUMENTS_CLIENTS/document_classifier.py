# -*- coding: utf-8 -*-
"""
Classification des documents clients BM.
Objectif: reconnaitre le formulaire, meme si l'installateur ou le pollueur CEE change.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


def strip_accents(s: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFD', s or '') if unicodedata.category(c) != 'Mn')


def norm(s: str) -> str:
    s = strip_accents(s or '').upper()
    s = s.replace("Œ", "OE")
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Classification:
    code: str
    label: str
    base_filename: str
    confidence: str  # strong / medium / weak
    score: int


DOCUMENT_DEFS: dict[str, dict] = {
    "CNI": {
        "label": "CNI",
        "base_filename": "CNI",
        "strong": [
            "CARTE NATIONALE D IDENTITE",
            "CARTE D IDENTITE",
            "REPUBLIQUE FRANCAISE",
        ],
        "medium": ["IDENTITE", "NATIONALITE FRANCAISE", "DATE DE NAISSANCE", "LIEU DE NAISSANCE"],
        "weak": ["PREFECTURE", "SIGNATURE DU TITULAIRE"],
        "threshold": 7,
    },
    "AVIS_IMPOT": {
        "label": "Avis d'impot",
        "base_filename": "Avis_impot",
        "strong": [
            "IMPOT SUR LES REVENUS DE L ANNEE 2024",
            "AVIS D IMPOT SUR LES REVENUS",
            "AVIS D IMPOSITION",
            "DIRECTION GENERALE DES FINANCES PUBLIQUES",
        ],
        "medium": ["REVENUS 2024", "ETABLI EN 2025", "POUR JUSTIFIER DE VOS REVENUS", "SOMME QU IL VOUS RESTE A PAYER"],
        "weak": ["NUMERO FISCAL", "REVENU FISCAL DE REFERENCE", "DECLARANT"],
        "threshold": 7,
    },
    "TAXE_FONCIERE_OU_ACTE_NOTARIE": {
        "label": "Taxe fonciere ou acte notarie",
        "base_filename": "Taxe_fonciere_ou_acte_notarie",
        "strong": ["TAXE FONCIERE", "AVIS DE TAXE FONCIERE", "ACTE NOTARIE", "ATTESTATION NOTARIEE"],
        "medium": ["PROPRIETES BATIES", "NOTAIRE", "OFFICE NOTARIAL", "ACQUISITION", "REFERENCE CADASTRALE"],
        "weak": ["TITRE DE PROPRIETE", "SERVICE DE LA PUBLICITE FONCIERE"],
        "threshold": 7,
    },
    "CADRE_CONTRIBUTION": {
        "label": "Cadre de contribution",
        "base_filename": "Cadre_contribution",
        "strong": [
            "CERTIFICATS D ECONOMIES D ENERGIE",
            "CERTIFICAT D ECONOMIES D ENERGIE",
            "DISPOSITIF CEE",
            "FICHE CEE",
            "NATURE DES TRAVAUX",
            "PRIME D UN MONTANT",
            "BON D ACHAT",
        ],
        "medium": [
            "ECONOMIES D ENERGIE",
            "OPERATIONS STANDARDISEES",
            "BENEFICE DE",
            "DATE DE CETTE PROPOSITION",
            "FAITES REALISER PLUSIEURS DEVIS",
        ],
        "weak": ["CEE", "BAR TH", "MEDIATION DE LA CONSOMMATION"],
        "threshold": 8,
    },
    "MANDAT_MPR": {
        "label": "Mandat MPR",
        "base_filename": "Mandat_MPR",
        "strong": [
            "MANDAT ADMINISTRATIF",
            "MANDAT FINANCIER",
            "MA PRIME RENOV",
            "MAPRIMERENOV",
            "DEMANDE DE PRIME",
            "DEMANDE DE PAIEMENT",
            "MANDANT",
            "MANDATAIRE",
        ],
        "medium": [
            "ANAH",
            "AGENCE NATIONALE DE L HABITAT",
            "PRIME DE TRANSITION ENERGETIQUE",
            "CONSTITUTION D UNE DEMANDE",
            "PERCEPTION DE LA PRIME",
            "PARTIE RESERVEE AU MANDANT",
            "PARTIE RESERVEE AU MANDATAIRE",
        ],
        "weak": ["MANDAT", "MPR", "JE DONNE MANDAT", "J ATTESTE", "JE M ENGAGE"],
        "threshold": 9,
    },
    "DEVIS": {
        "label": "Devis",
        "base_filename": "Devis",
        "strong": [
            "DEVIS",
            "DATE DE DEVIS",
            "ADRESSE DES TRAVAUX",
            "TOTAL TTC",
            "TOTAL H T",
            "TOTAL HT",
            "RESTE A PAYER",
            "BON POUR ACCORD",
        ],
        "medium": [
            "NUMERO CLIENT",
            "DETAIL QTE",
            "PU HT",
            "PU TTC",
            "TVA",
            "MODE DE PAIEMENT",
            "CE DEVIS EST GRATUIT",
            "CONDITIONS PARTICULIERES RELATIVES A L AIDE",
        ],
        "weak": ["MONTANT HT", "MONTANT TTC", "PRIME CEE", "ESTIMATION MAPRIMERENOV"],
        "threshold": 8,
    },
    "ATTESTATION_REPRESENTANT_UNIQUE": {
        "label": "Attestation representant unique",
        "base_filename": "Attestation_representant_unique",
        "strong": [
            "ATTESTATION SUR L HONNEUR DU REPRESENTANT UNIQUE",
            "REPRESENTANT UNIQUE",
            "BIEN EN INDIVISION",
            "ENSEMBLE DES INDIVISAIRES",
        ],
        "medium": [
            "PROPRIETAIRE EN INDIVISION",
            "INDIVISION",
            "INDIVISAIRES",
            "DUMENT MANDATE",
            "DEMANDE D AIDE PORTANT SUR UN BIEN EN INDIVISION",
        ],
        "weak": ["ATTESTE SUR L HONNEUR", "AGENCE NATIONALE DE L HABITAT"],
        "threshold": 8,
    },
}


def keyword_score(text_norm: str, definition: dict) -> int:
    score = 0
    for kw in definition.get("strong", []):
        if norm(kw) in text_norm:
            score += 5
    for kw in definition.get("medium", []):
        if norm(kw) in text_norm:
            score += 3
    for kw in definition.get("weak", []):
        if norm(kw) in text_norm:
            score += 1
    return score



def contains_any(text_norm: str, phrases: list[str]) -> bool:
    return any(norm(x) in text_norm for x in phrases)


def looks_like_cgv_devis_page(text: str) -> bool:
    """Pages annexes/CGV qui font partie du devis complet, pas un Cadre/Mandat.

    Attention: les vrais cadres contribution ont aussi une ligne de mediation avec
    "code de la consommation". On ne doit donc PAS classer CGV sur ce seul mot.
    """
    t = norm(text)
    if contains_any(t, [
        "LE DISPOSITIF NATIONAL DES CERTIFICATS D ECONOMIES D ENERGIE",
        "DANS LE CADRE DE SON PARTENARIAT",
        "AU BENEFICE DE",
        "DATE DE CETTE PROPOSITION",
    ]):
        return False
    strong_cgv = contains_any(t, [
        "CONDITIONS GENERALES DE VENTE", "CONDITIONS GENERALES",
        "CLAUSE DE RESERVE DE PROPRIETE", "CLAUSE PENALE", "GARANTIE DECENNALE",
        "DISPOSITIONS DU CODE DE LA CONSOMMATION",
    ])
    article_hits = sum(1 for kw in ["ARTICLE 8", "ARTICLE 9", "ARTICLE 10", "ARTICLE 20", "ARTICLE 21", "ARTICLE 22", "ARTICLE 23"] if norm(kw) in t)
    legal_hits = sum(1 for kw in ["DROIT DE RETRACTATION", "INFORMATION CLAUSE", "CODE DE LA CONSOMMATION"] if norm(kw) in t)
    return strong_cgv or article_hits >= 2 or (article_hits >= 1 and legal_hits >= 1)


def looks_like_cadre_contribution_page2(text: str) -> bool:
    """Page 2 du cadre contribution CEE.

    Elle ne contient pas toujours l'en-tete "Le dispositif national...",
    mais contient les avertissements officiels, les rubriques "Ou se renseigner"
    et "Ou s'informer". On exclut les CGV/devis pour ne pas recouper les gros devis.
    """
    t = norm(text)
    if looks_like_cgv_devis_page(text):
        return False
    page2_hits = sum(1 for kw in [
        "FAITES REALISER PLUSIEURS DEVIS",
        "SEULES LES PROPOSITIONS REMISES AVANT L ACCEPTATION DU DEVIS",
        "VOUS NE POUVEZ PAS CUMULER PLUSIEURS OFFRES CEE",
        "OU SE RENSEIGNER POUR BENEFICIER DE CETTE OFFRE",
        "OU S INFORMER SUR LES AIDES",
        "SITE DU RESEAU FAIRE",
        "UN CONTROLE DES TRAVAUX EFFECTUES DANS VOTRE LOGEMENT",
        "MEDIATION",
    ] if norm(kw) in t)
    # 3 indices suffisent pour une page 2 de cadre; 2 si CEE/prime est aussi present.
    has_cee_context = contains_any(t, ["CEE", "CERTIFICATS D ECONOMIES D ENERGIE", "OFFRES CEE", "PRIME"])
    return page2_hits >= 3 or (page2_hits >= 2 and has_cee_context)


def looks_like_real_cadre_contribution(text: str) -> bool:
    """Vrai formulaire cadre contribution CEE. Evite les clauses CEE presentes dans les CGV/devis."""
    t = norm(text)
    if looks_like_cgv_devis_page(text):
        return False
    if looks_like_cadre_contribution_page2(text):
        return True
    strong_form = contains_any(t, [
        "LE DISPOSITIF NATIONAL DES CERTIFICATS D ECONOMIES D ENERGIE",
        "DANS LE CADRE DE SON PARTENARIAT",
    ])
    form_hits = sum(1 for kw in [
        "AU BENEFICE DE", "DATE DE CETTE PROPOSITION", "NATURE DES TRAVAUX", "FICHE CEE",
        "SIGNATURE BENEFICIAIRE", "UNE PRIME D UN MONTANT", "FAITES REALISER PLUSIEURS DEVIS",
    ] if norm(kw) in t)
    return strong_form and form_hits >= 3


def looks_like_real_mandat_mpr(text: str) -> bool:
    """Vrai formulaire Mandat MPR, pas une clause qui mentionne mandataire/Anah."""
    t = norm(text)
    form_hits = sum(1 for kw in [
        "MANDAT ADMINISTRATIF", "MANDAT FINANCIER", "CE FORMULAIRE DOIT OBLIGATOIREMENT ETRE UTILISE",
        "JE DONNE MANDAT", "PARTIE RESERVEE AU MANDANT", "PARTIE RESERVEE AU MANDATAIRE",
        "DONNE MANDAT A", "VOUS VOULEZ DESIGNER UN MANDATAIRE",
    ] if norm(kw) in t)
    has_mpr_anah = contains_any(t, ["MA PRIME RENOV", "MAPRIMERENOV", "ANAH", "AGENCE NATIONALE DE L HABITAT"])
    return form_hits >= 1 and has_mpr_anah


def valid_candidate(code: str, text: str) -> bool:
    if code == "CADRE_CONTRIBUTION":
        return looks_like_real_cadre_contribution(text)
    if code == "MANDAT_MPR":
        return looks_like_real_mandat_mpr(text)
    return True


def classify_text(text: str) -> Classification:
    t = norm(text)

    # PRIORITE CADRE CONTRIBUTION:
    # Le nom du fichier peut contenir "Devis", mais seul le CONTENU decide.
    # Si la page ressemble au vrai formulaire Cadre contribution CEE, on force Cadre
    # avant de scorer Devis, car le formulaire contient souvent le mot "devis"
    # dans les phrases "Faites realiser plusieurs devis".
    if looks_like_real_cadre_contribution(text) or looks_like_cadre_contribution_page2(text):
        d = DOCUMENT_DEFS["CADRE_CONTRIBUTION"]
        return Classification("CADRE_CONTRIBUTION", d["label"], d["base_filename"], "strong", 120)

    # PRIORITE MANDAT MPR: evite qu'une mention ANAH/mandataire dans un devis
    # soit prise pour mandat, mais force le vrai formulaire officiel.
    if looks_like_real_mandat_mpr(text):
        d = DOCUMENT_DEFS["MANDAT_MPR"]
        return Classification("MANDAT_MPR", d["label"], d["base_filename"], "strong", 115)

    scored = []
    for code, definition in DOCUMENT_DEFS.items():
        score = keyword_score(t, definition)
        # Penalites anti-faux positifs: les CGV du devis parlent parfois de CEE/ANAH/mandataire.
        if code in ("CADRE_CONTRIBUTION", "MANDAT_MPR") and not valid_candidate(code, text):
            score = -1
        scored.append((score, code, definition))
    scored.sort(reverse=True, key=lambda x: x[0])

    for best_score, best_code, best_def in scored:
        if best_score < 0:
            continue
        if best_score >= best_def.get("threshold", 8):
            confidence = "strong"
        elif best_score >= max(5, best_def.get("threshold", 8) - 3):
            confidence = "medium"
        else:
            continue
        return Classification(best_code, best_def["label"], best_def["base_filename"], confidence, best_score)

    return Classification("A_VERIFIER", "A verifier", "A_VERIFIER", "weak", scored[0][0] if scored else 0)

def continuation_score(text: str, previous_code: str) -> int:
    """Score permettant de rattacher une page faible a la page precedente."""
    t = norm(text)
    rules = {
        "DEVIS": [
            "TOTAL TTC", "TOTAL HT", "RESTE A PAYER", "BON POUR ACCORD", "MODE DE PAIEMENT",
            "CONDITIONS PARTICULIERES", "CE DEVIS EST GRATUIT", "DETAIL QTE", "PRIME CEE", "CONDITIONS GENERALES DE VENTE", "CONDITIONS GENERALES", "CODE DE LA CONSOMMATION",
            "DROIT DE RETRACTATION", "CLAUSE DE RESERVE DE PROPRIETE", "GARANTIE DECENNALE", "ARTICLE 8", "ARTICLE 20",
        ],
        "MANDAT_MPR": [
            "J ATTESTE", "JE M ENGAGE", "JE SUIS INFORME", "PARTIE RESERVEE AU MANDANT",
            "PARTIE RESERVEE AU MANDATAIRE", "ANAH", "MAPRIMERENOV", "MA PRIME RENOV",
        ],
        "AVIS_IMPOT": ["DIRECTION GENERALE DES FINANCES PUBLIQUES", "REVENUS", "NUMERO FISCAL", "REVENU FISCAL"],
        "TAXE_FONCIERE_OU_ACTE_NOTARIE": ["TAXE FONCIERE", "PROPRIETES BATIES", "NOTAIRE", "ACTE"],
        "CADRE_CONTRIBUTION": [
            "CEE", "CERTIFICATS D ECONOMIES D ENERGIE", "FICHE CEE", "NATURE DES TRAVAUX",
            "FAITES REALISER PLUSIEURS DEVIS", "OU SE RENSEIGNER POUR BENEFICIER DE CETTE OFFRE",
            "OU S INFORMER SUR LES AIDES", "SITE DU RESEAU FAIRE",
            "VOUS NE POUVEZ PAS CUMULER PLUSIEURS OFFRES CEE",
        ],
        "ATTESTATION_REPRESENTANT_UNIQUE": ["INDIVISION", "INDIVISAIRES", "REPRESENTANT UNIQUE"],
        "CNI": ["REPUBLIQUE FRANCAISE", "IDENTITE", "NATIONALITE"],
    }
    return sum(1 for kw in rules.get(previous_code, []) if norm(kw) in t)
