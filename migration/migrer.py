#!/usr/bin/env python3
"""
Migration des 7 fichiers Excel de l'ENSIASD Taroudant vers Odoo 20.

Étapes : lecture -> nettoyage -> dédoublonnage -> contrôles de cohérence
-> mapping vers les modèles Odoo -> CSV d'import + rapport qualité.

Les classeurs sont chargés dans des DataFrames pandas ; les règles de
nettoyage s'appliquent ligne par ligne pour tracer chaque correction
(fichier, ligne Excel, valeur avant/après) ; les CSV d'import et les
synthèses du rapport qualité sont produits avec pandas.

Usage :
    python3 migrer.py [dossier_source] [dossier_sortie]

Par défaut : ./donnees_source  ->  ./sortie
Dépendances : pandas, openpyxl (pip install pandas openpyxl)
"""
import datetime as dt
import difflib
import os
import re
import sys
import unicodedata
from collections import Counter, OrderedDict, defaultdict

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# ---------------------------------------------------------------------------
# Référentiels (règles de normalisation)
# ---------------------------------------------------------------------------
ANNEE_UNIVERSITAIRE = (2025, 2026)  # sept. 2025 -> août 2026
DOMAINE_EMAIL_ETUDIANT = "edu.uiz.ac.ma"
DOMAINE_EMAIL_PROF = "uiz.ac.ma"

FILIERES = OrderedDict([
    ("SDBDIA", "Sciences des Données, Big Data & IA"),
    ("SITCN", "Sécurité IT et Confiance Numérique"),
    ("IL", "Ingénierie Logicielle"),
])

# Variantes rencontrées dans les fichiers -> code officiel
ALIAS_FILIERE = {
    "sdbdia": "SDBDIA", "sdbd-ia": "SDBDIA", "sciences des donnees": "SDBDIA",
    "big data & ia": "SDBDIA", "big data et ia": "SDBDIA",
    "sciences des donnees, big data & ia": "SDBDIA",
    "sitcn": "SITCN", "s.i.t.c.n": "SITCN", "securite it": "SITCN",
    "cybersecurite": "SITCN", "securite it et confiance numerique": "SITCN",
    "il": "IL", "ingenierie logicielle": "IL", "ing. log.": "IL",
    "ing log": "IL", "genie logiciel": "IL",
}

JOURS = OrderedDict([
    ("0", "Lundi"), ("1", "Mardi"), ("2", "Mercredi"),
    ("3", "Jeudi"), ("4", "Vendredi"), ("5", "Samedi"),
])
ALIAS_JOUR = {
    "lun": "0", "lundi": "0", "mar": "1", "mardi": "1", "mer": "2",
    "mercredi": "2", "jeu": "3", "jeudi": "3", "ven": "4", "vendredi": "4",
    "sam": "5", "samedi": "5",
}

GRADES = {"pa": "Professeur Assistant", "ph": "Professeur Habilité",
          "pes": "Professeur de l'Enseignement Supérieur"}
ALIAS_GRADE = {"pa": "pa", "prof. assistant": "pa", "professeur assistant": "pa",
               "ph": "ph", "professeur habilite": "ph",
               "pes": "pes"}

VILLES = ["Taroudant", "Agadir", "Inezgane", "Aït Melloul", "Tiznit",
          "Ouled Teima", "Marrakech"]

MOIS_FR = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5,
           "juin": 6, "juillet": 7, "aout": 8, "septembre": 9,
           "octobre": 10, "novembre": 11, "decembre": 12}

TYPES_SEANCE = {"cours": "cours", "td": "td", "tp": "tp"}
SEMESTRES = {"1": "s1", "s1": "s1", "semestre 1": "s1", "2": "s2", "s2": "s2",
             "semestre 2": "s2"}


# ---------------------------------------------------------------------------
# Journal qualité
# ---------------------------------------------------------------------------
class Journal:
    def __init__(self):
        self.corrections = []
        self.rejets = []
        self.avertissements = []
        self.stats = OrderedDict()

    def stat(self, fichier, cle, n=1):
        self.stats.setdefault(fichier, Counter())[cle] += n

    def corr(self, fichier, ligne, ref, champ, avant, apres, regle):
        self.corrections.append(dict(fichier=fichier, ligne=ligne, ref=ref, champ=champ,
                                     avant=_txt(avant), apres=_txt(apres), regle=regle,
                                     categorie=categorie(regle)))

    def rejet(self, fichier, ligne, ref, motif, donnees):
        self.rejets.append(dict(fichier=fichier, ligne=ligne, ref=ref, motif=motif,
                                donnees=" | ".join(_txt(v) for v in donnees)))

    def avert(self, fichier, ligne, ref, champ, message):
        self.avertissements.append(dict(fichier=fichier, ligne=ligne, ref=ref,
                                        champ=champ, message=message))


J = Journal()


def categorie(regle):
    """Classe chaque règle : normalisation de format, correction d'erreur, enrichissement, dédoublonnage."""
    r = regle.lower()
    if "doublon" in r:
        return "Dédoublonnage"
    if any(k in r for k in ("généré", "déduit", "déduite")):
        return "Enrichissement"
    if any(k in r for k in ("format international", "majuscules", "casse", "normalisé", "normalisée",
                            "converti", "convertie", "-> code", "-> nombre", "-> identifiant",
                            "texte ->")):
        return "Normalisation"
    return "Correction d'erreur"


def _txt(v):
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M") if (v.hour or v.minute) else v.strftime("%Y-%m-%d")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    return str(v)


# ---------------------------------------------------------------------------
# Fonctions de normalisation
# ---------------------------------------------------------------------------
def sans_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def cle_txt(s):
    """Clé de comparaison : minuscules, sans accents, espaces réduits."""
    if s is None:
        return ""
    return re.sub(r"\s+", " ", sans_accents(str(s)).lower()).strip()


def vide(v):
    return v is None or (isinstance(v, str) and not v.strip())


def norm_filiere(v):
    if vide(v):
        return None
    k = cle_txt(v)
    if k.upper() in FILIERES:
        return k.upper()
    return ALIAS_FILIERE.get(k)


def norm_nom(v):
    return re.sub(r"\s+", " ", str(v)).strip().upper() if not vide(v) else None


def norm_prenom(v):
    if vide(v):
        return None
    s = re.sub(r"\s+", " ", str(v)).strip()
    return " ".join(p[:1].upper() + p[1:].lower() for p in s.split(" "))


def norm_code_module(v):
    if vide(v):
        return None
    m = re.fullmatch(r"M\s*-?\s*(\d{1,2})", str(v).strip().upper())
    return f"M{int(m.group(1)):02d}" if m else None


def norm_cne(v):
    if vide(v):
        return None
    return re.sub(r"\s+", "", str(v)).upper()


def norm_telephone(v):
    """Format E.164 marocain : +2126XXXXXXXX / +2127XXXXXXXX."""
    if vide(v):
        return None
    chiffres = re.sub(r"\D", "", str(int(v)) if isinstance(v, (int, float)) else str(v))
    if len(chiffres) == 12 and chiffres.startswith("212"):
        national = chiffres[3:]
    elif len(chiffres) == 10 and chiffres.startswith("0"):
        national = chiffres[1:]
    elif len(chiffres) == 9 and chiffres[0] in "567":
        national = chiffres  # zéro initial perdu par Excel (cellule numérique)
    else:
        return None
    if national[0] not in "567":
        return None
    return "+212" + national


RE_EMAIL = re.compile(r"^[a-z0-9._-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")


def norm_email(v):
    """Retourne (email_corrigé|None, a_été_modifié)."""
    if vide(v):
        return None, False
    brut = str(v)
    e = brut.strip().lower()
    e = re.sub(r"@+", "@", e)
    if "@" in e:
        local, dom = e.split("@", 1)
        dom = dom.replace(",", ".")
        e = f"{local}@{dom}"
    return (e if RE_EMAIL.match(e) else None), e != brut


def slug(s):
    return re.sub(r"[^a-z0-9]", "", cle_txt(s))


def parse_date(v):
    """Accepte datetime Excel, ISO, jj/mm/aaaa, jj-mm-aa, jj.mm.aaaa, '15 août 2004'."""
    if vide(v):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = cle_txt(v)
    m = re.fullmatch(r"(\d{1,2}) ([a-z]+) (\d{4})", s)
    if m and m.group(2) in MOIS_FR:
        return dt.date(int(m.group(3)), MOIS_FR[m.group(2)], int(m.group(1)))
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_heure(v):
    """Retourne l'heure en nombre décimal (8h30 -> 8.5)."""
    if vide(v):
        return None
    if isinstance(v, dt.time):
        return v.hour + v.minute / 60
    if isinstance(v, dt.datetime):
        return v.hour + v.minute / 60
    if isinstance(v, (int, float)) and 0 <= v < 1:  # fraction de jour Excel
        return round(v * 24, 4)
    s = str(v).strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d{1,2})(?:[h:.](\d{2})?)?", s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if h > 23 or mi > 59:
        return None
    return h + mi / 60


def parse_duree(v):
    """Durée en minutes : 90, '1h30', '1,5 h', '90 min', '2h00', '2 h'."""
    if vide(v):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().lower().replace(" ", "").replace(",", ".")
    m = re.fullmatch(r"(\d+)min", s)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)h(\d{2})?", s)
    if m:
        return int(round(float(m.group(1)) * 60)) + int(m.group(2) or 0)
    if s.isdigit():
        return int(s)
    return None


def parse_note(v):
    """Retourne (valeur|None, absent: bool, valide: bool)."""
    if vide(v):
        return None, False, True
    if isinstance(v, str):
        s = cle_txt(v)
        if s in ("abs", "absent", "absente", "abs."):
            return None, True, True
        try:
            v = float(s.replace(",", "."))
        except ValueError:
            return None, False, False
    v = float(v)
    return v, False, 0 <= v <= 20


def hfmt(h):
    return f"{int(h):02d}:{int(round((h - int(h)) * 60)):02d}"


def chevauche(a1, a2, b1, b2):
    return a1 < b2 and b1 < a2


def lire(fichier, feuille=None):
    """Charge une feuille Excel avec pandas.

    Renvoie une liste de (numéro de ligne Excel, dict colonne -> valeur) ; les cellules
    vides valent None et les lignes entièrement vides sont ignorées.
    """
    df = pd.read_excel(fichier, sheet_name=feuille if feuille else 0, dtype=object, engine="openpyxl")
    df.columns = [str(c).strip() for c in df.columns]
    df.index = df.index + 2                     # ligne 1 = en-tête dans Excel
    df = df.dropna(how="all")                   # lignes entièrement vides
    out = []
    for i, r in df.iterrows():
        valeurs = {k: (None if pd.isna(v) else v.to_pydatetime() if isinstance(v, pd.Timestamp) else v)
                   for k, v in r.items()}
        if not all(vide(v) for v in valeurs.values()):
            out.append((int(i), valeurs))
    return out


def corrige_ville(v, fic, ligne, ref):
    if vide(v):
        return None
    brut = str(v)
    k = cle_txt(brut)
    cibles = {cle_txt(x): x for x in VILLES}
    if k in cibles:
        ville = cibles[k]
    else:
        proche = difflib.get_close_matches(k, list(cibles), n=1, cutoff=0.8)
        if not proche:
            J.avert(fic, ligne, ref, "Ville", f"Ville inconnue du référentiel : {brut!r} (conservée)")
            return brut.strip().title()
        ville = cibles[proche[0]]
    if ville != brut:
        regle = "Correction orthographique (référentiel des villes)" if k not in cibles else "Casse / espaces normalisés"
        J.corr(fic, ligne, ref, "Ville", brut, ville, regle)
    return ville


# ---------------------------------------------------------------------------
# 1. Professeurs
# ---------------------------------------------------------------------------
def traiter_professeurs(src, modules_par_nom):
    fic = "2_professeurs.xlsx"
    lignes = lire(os.path.join(src, fic))
    J.stat(fic, "lignes lues", len(lignes))
    profs = OrderedDict()
    for ligne, r in lignes:
        code = str(r["ID_Prof"]).strip().upper() if not vide(r["ID_Prof"]) else None
        if not code or not re.fullmatch(r"P\d{2}", code):
            J.rejet(fic, ligne, code, "Identifiant professeur absent ou invalide", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        p = OrderedDict(code=code, ligne=ligne)
        p["nom"] = norm_nom(r["Nom"])
        p["prenom"] = norm_prenom(r["Prénom"])
        if r["Nom"] != p["nom"]:
            J.corr(fic, ligne, code, "Nom", r["Nom"], p["nom"], "Nom en majuscules")
        if r["Prénom"] != p["prenom"]:
            J.corr(fic, ligne, code, "Prénom", r["Prénom"], p["prenom"], "Prénom en casse titre")
        email, modif = norm_email(r["Email"])
        if email and modif:
            J.corr(fic, ligne, code, "Email", r["Email"], email, "Email nettoyé")
        p["email"] = email
        tel = norm_telephone(r["Téléphone"])
        if tel and str(r["Téléphone"]) != tel:
            J.corr(fic, ligne, code, "Téléphone", r["Téléphone"], tel, "Format international +212")
        p["tel"] = tel
        g = ALIAS_GRADE.get(cle_txt(r["Grade"])) if not vide(r["Grade"]) else None
        if g and r["Grade"] != g.upper():
            J.corr(fic, ligne, code, "Grade", r["Grade"], g.upper(), "Grade normalisé (PA/PH/PES)")
        p["grade"] = g
        p["departement"] = str(r["Département"]).strip() if not vide(r["Département"]) else None
        d = parse_date(r["Date de recrutement"])
        if d and not isinstance(r["Date de recrutement"], dt.datetime):
            J.corr(fic, ligne, code, "Date de recrutement", r["Date de recrutement"], d, "Date saisie en texte convertie en date (AAAA-MM-JJ)")
        p["date_recrutement"] = d
        # Modules enseignés : séparateurs hétérogènes, codes ou intitulés
        mods, brut = [], r["Modules enseignés"]
        for morceau in re.split(r"[/;,+]", str(brut or "")):
            morceau = morceau.strip()
            if not morceau:
                continue
            c = norm_code_module(morceau)
            if not c:
                c = modules_par_nom.get(cle_txt(morceau))
            if c:
                mods.append(c)
            else:
                J.avert(fic, ligne, code, "Modules enseignés", f"Module non reconnu : {morceau!r}")
        p["modules"] = sorted(set(mods))
        if brut and ", ".join(p["modules"]) != str(brut):
            J.corr(fic, ligne, code, "Modules enseignés", brut, ", ".join(p["modules"]),
                   "Liste de codes normalisée (séparateurs, casse, intitulés -> codes)")

        if code in profs:  # doublon : fusion, on complète les champs vides
            prem = profs[code]
            for k, v in p.items():
                if k in ("ligne",):
                    continue
                if (prem.get(k) in (None, [], "")) and v not in (None, [], ""):
                    prem[k] = v
            J.corr(fic, ligne, code, "(ligne)", f"doublon de la ligne {prem['ligne']}", "fusionnée",
                   "Doublon sur ID_Prof : fusion et suppression")
            J.stat(fic, "doublons supprimés")
            continue
        profs[code] = p

    for code, p in profs.items():
        if not p["email"]:
            p["email"] = f"{slug(p['prenom'])}.{slug(p['nom'])[:1]}@{DOMAINE_EMAIL_PROF}"
            J.corr(fic, p["ligne"], code, "Email", "", p["email"],
                   "Email manquant généré selon la convention prenom.initiale@uiz.ac.ma (à confirmer)")
        if not p["tel"]:
            J.avert(fic, p["ligne"], code, "Téléphone", "Téléphone manquant (à compléter)")
        if not p["grade"]:
            J.avert(fic, p["ligne"], code, "Grade", "Grade manquant (à compléter par les RH)")
    J.stat(fic, "enregistrements importés", len(profs))
    return profs


def trouver_prof(texte, profs):
    """Associe un nom libre ('Pr. Bennis', 'TAZI Nadia') à un code professeur."""
    if vide(texte):
        return None
    s = str(texte).strip()
    if re.fullmatch(r"[Pp]\d{2}", s):
        return s.upper() if s.upper() in profs else None
    s = re.sub(r"^(pr\.?|dr\.?|m\./mme|mme|m\.)\s*", "", cle_txt(s))
    mots = set(s.replace("-", " ").split())
    cands = []
    for code, p in profs.items():
        nom = set(cle_txt(p["nom"]).split())
        prenom = cle_txt(p["prenom"])
        if nom <= mots or (cle_txt(p["nom"]) in s and (prenom in s or not mots - nom)):
            cands.append(code)
    if len(cands) > 1:
        cands = [c for c in cands if cle_txt(profs[c]["prenom"]) in s] or cands
    return cands[0] if len(cands) == 1 else None


# ---------------------------------------------------------------------------
# 2. Filières et modules
# ---------------------------------------------------------------------------
def traiter_modules(src):
    fic = "3_modules_filieres.xlsx"
    fil_lignes = lire(os.path.join(src, fic), "Filieres")
    filieres = OrderedDict()
    for ligne, r in fil_lignes:
        code = norm_filiere(r["Code filière"])
        filieres[code] = dict(code=code, nom=str(r["Intitulé de la filière"]).strip(),
                              coordinateur=str(r["ID coordonnateur"]).strip().upper())
    J.stat(fic + " [Filieres]", "lignes lues", len(fil_lignes))
    J.stat(fic + " [Filieres]", "enregistrements importés", len(filieres))

    lignes = lire(os.path.join(src, fic), "Modules")
    fic_m = fic + " [Modules]"
    J.stat(fic_m, "lignes lues", len(lignes))
    par_code = OrderedDict()
    vus = set()
    for ligne, r in lignes:
        code = norm_code_module(r["Code module"])
        fil = norm_filiere(r["Filière"])
        if not code or not fil:
            J.rejet(fic_m, ligne, r["Code module"], "Code module ou filière non reconnu", r.values())
            J.stat(fic_m, "lignes rejetées")
            continue
        if fil != r["Filière"]:
            J.corr(fic_m, ligne, code, "Filière", r["Filière"], fil, "Libellé de filière -> code officiel")
        if (code, fil) in vus:
            J.corr(fic_m, ligne, code, "(ligne)", f"{code}/{fil} déjà présent", "supprimée", "Doublon module/filière supprimé")
            J.stat(fic_m, "doublons supprimés")
            continue
        vus.add((code, fil))
        m = par_code.setdefault(code, dict(code=code, noms=Counter(), filieres=[], semestres=Counter(),
                                           volumes=Counter(), coefs=Counter(), resp=Counter(), lignes=[]))
        m["lignes"].append(ligne)
        m["filieres"].append(fil)
        m["noms"][str(r["Intitulé du module"]).strip()] += 1
        sem = SEMESTRES.get(cle_txt(r["Semestre"]))
        if sem:
            m["semestres"][sem] += 1
            if str(r["Semestre"]) != "S1":
                J.corr(fic_m, ligne, code, "Semestre", r["Semestre"], sem.upper(), "Semestre normalisé (S1..S6)")
        vol = parse_duree(str(r["Volume horaire"]).lower().replace("heures", "h").replace(" ", "")) if not isinstance(r["Volume horaire"], (int, float)) else int(r["Volume horaire"])
        if isinstance(vol, int) and not isinstance(r["Volume horaire"], (int, float)):
            vol = vol // 60  # parse_duree renvoie des minutes pour "48h"
            J.corr(fic_m, ligne, code, "Volume horaire", r["Volume horaire"], vol, "Texte -> nombre d'heures")
        if vol:
            m["volumes"][vol] += 1
        if not vide(r["Coefficient"]):
            m["coefs"][float(r["Coefficient"])] += 1
        if not vide(r["ID prof responsable"]):
            m["resp"][str(r["ID prof responsable"]).strip().upper()] += 1

    modules = OrderedDict()
    for code, m in par_code.items():
        # Intitulé : on retient la forme la plus fréquente, accents compris
        noms = m["noms"].most_common()
        nom = max(noms, key=lambda x: (x[1], sum(1 for c in x[0] if ord(c) > 127)))[0]
        for n, _ in noms:
            if n != nom:
                J.corr(fic_m, m["lignes"][0], code, "Intitulé", n, nom, "Intitulé harmonisé (variante orthographique)")
        coef = m["coefs"].most_common(1)[0][0] if m["coefs"] else None
        if coef and sum(m["coefs"].values()) < len(m["filieres"]):
            J.corr(fic_m, m["lignes"][0], code, "Coefficient", "vide (au moins une ligne)", coef,
                   "Coefficient manquant déduit des autres lignes du même module")
        resp = m["resp"].most_common(1)[0][0] if m["resp"] else None
        if resp and sum(m["resp"].values()) < len(m["filieres"]):
            J.corr(fic_m, m["lignes"][0], code, "ID prof responsable", "vide (au moins une ligne)", resp,
                   "Responsable manquant déduit des autres lignes du même module")
        if len(m["coefs"]) > 1 or len(m["volumes"]) > 1:
            J.avert(fic_m, m["lignes"][0], code, "Coefficient/Volume", "Valeurs différentes selon la filière : valeur majoritaire retenue")
        modules[code] = dict(code=code, nom=nom, filieres=m["filieres"],
                             semestre=m["semestres"].most_common(1)[0][0] if m["semestres"] else "s1",
                             volume=m["volumes"].most_common(1)[0][0] if m["volumes"] else None,
                             coef=coef, responsable=resp, enseignants=set())
    J.stat(fic_m, "enregistrements importés", len(modules))
    return filieres, modules


# ---------------------------------------------------------------------------
# 3. Étudiants
# ---------------------------------------------------------------------------
def traiter_etudiants(src, filiere_depuis_notes):
    fic = "1_etudiants.xlsx"
    lignes = lire(os.path.join(src, fic))
    J.stat(fic, "lignes lues", len(lignes))
    etu = OrderedDict()
    for ligne, r in lignes:
        cne = norm_cne(r["CNE"])
        if not cne or not re.fullmatch(r"[A-Z]\d{9}", cne):
            J.rejet(fic, ligne, r["CNE"], "CNE absent ou invalide", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if cne != r["CNE"]:
            J.corr(fic, ligne, cne, "CNE", r["CNE"], cne, "Espaces supprimés, majuscules")
        e = OrderedDict(cne=cne, ligne=ligne)
        e["cin"] = str(r["CIN"]).strip().upper() if not vide(r["CIN"]) else None
        e["nom"] = norm_nom(r["Nom"])
        e["prenom"] = norm_prenom(r["Prénom"])
        if r["Nom"] != e["nom"]:
            J.corr(fic, ligne, cne, "Nom", r["Nom"], e["nom"], "Nom en majuscules, espaces supprimés")
        if r["Prénom"] != e["prenom"]:
            J.corr(fic, ligne, cne, "Prénom", r["Prénom"], e["prenom"], "Prénom en casse titre")
        sx = cle_txt(r["Sexe"])
        e["sexe"] = "m" if sx in ("m", "h", "homme", "masculin") else "f" if sx in ("f", "femme", "feminin") else None
        if e["sexe"] and r["Sexe"] not in ("M", "F"):
            J.corr(fic, ligne, cne, "Sexe", r["Sexe"], e["sexe"].upper(), "Sexe normalisé (M/F)")
        d = parse_date(r["Date de naissance"])
        if d and not isinstance(r["Date de naissance"], dt.datetime):
            J.corr(fic, ligne, cne, "Date de naissance", r["Date de naissance"], d, "Date saisie en texte convertie en date (AAAA-MM-JJ)")
        if d and not (1985 <= d.year <= 2010):
            J.avert(fic, ligne, cne, "Date de naissance", f"Date invraisemblable {d} : ignorée")
            d = None
        e["naissance"] = d
        email, modif = norm_email(r["Email"])
        if not vide(r["Email"]) and not email:
            J.avert(fic, ligne, cne, "Email", f"Email invalide {r['Email']!r}")
        elif email and modif:
            J.corr(fic, ligne, cne, "Email", r["Email"], email, "Email corrigé (virgule/@ en double)")
        e["email"] = email
        tel = norm_telephone(r["Téléphone"])
        if not vide(r["Téléphone"]) and not tel:
            J.avert(fic, ligne, cne, "Téléphone", f"Numéro invalide {r['Téléphone']!r}")
        elif tel and str(r["Téléphone"]) != tel:
            J.corr(fic, ligne, cne, "Téléphone", r["Téléphone"], tel, "Format international +212")
        e["tel"] = tel
        e["adresse"] = str(r["Adresse"]).strip() if not vide(r["Adresse"]) else None
        e["ville"] = corrige_ville(r["Ville"], fic, ligne, cne)
        f = norm_filiere(r["Filière"])
        if f and f != r["Filière"]:
            J.corr(fic, ligne, cne, "Filière", r["Filière"], f, "Libellé de filière -> code officiel")
        e["filiere"] = f
        e["inscription"] = parse_date(r["Date d'inscription"])

        if cne in etu:
            prem = etu[cne]
            completes = []
            for k, v in e.items():
                if k == "ligne":
                    continue
                if vide(prem.get(k)) and not vide(v):
                    prem[k] = v
                    completes.append(k)
            J.corr(fic, ligne, cne, "(ligne)", f"doublon de la ligne {prem['ligne']}",
                   "fusionnée" + (f" (complète : {', '.join(completes)})" if completes else ""),
                   "Doublon sur CNE : fusion des informations et suppression")
            J.stat(fic, "doublons supprimés")
            continue
        etu[cne] = e

    for cne, e in etu.items():
        if not e["filiere"]:
            f = filiere_depuis_notes.get(cne)
            if f:
                e["filiere"] = f
                J.corr(fic, e["ligne"], cne, "Filière", "", f, "Filière manquante déduite du fichier des notes")
            else:
                J.avert(fic, e["ligne"], cne, "Filière", "Filière manquante et non déductible")
        if not e["email"]:
            e["email"] = f"{slug(e['prenom'])}.{slug(e['nom'])}@{DOMAINE_EMAIL_ETUDIANT}"
            J.corr(fic, e["ligne"], cne, "Email", "", e["email"],
                   "Email institutionnel manquant généré (prenom.nom@edu.uiz.ac.ma) - à confirmer")
        if not e["tel"]:
            J.avert(fic, e["ligne"], cne, "Téléphone", "Téléphone manquant (à compléter)")
        if not e["cin"]:
            J.avert(fic, e["ligne"], cne, "CIN", "CIN manquante (à compléter)")
        if not e["naissance"]:
            J.avert(fic, e["ligne"], cne, "Date de naissance", "Date de naissance manquante (à compléter)")
    emails = Counter(e["email"] for e in etu.values())
    for cne, e in etu.items():
        if emails[e["email"]] > 1:
            J.avert(fic, e["ligne"], cne, "Email", "Email partagé par plusieurs étudiants")
    J.stat(fic, "enregistrements importés", len(etu))
    return etu


# ---------------------------------------------------------------------------
# 4. Horaires d'enseignement
# ---------------------------------------------------------------------------
def traiter_horaires(src, profs, modules):
    fic = "4_horaires_enseignement.xlsx"
    lignes = lire(os.path.join(src, fic))
    J.stat(fic, "lignes lues", len(lignes))
    seances, vus = [], set()
    for ligne, r in lignes:
        ref = f"L{ligne}"
        code = str(r["ID_Prof"]).strip().upper() if not vide(r["ID_Prof"]) else None
        if not code:
            code = trouver_prof(r["Professeur"], profs)
            if code:
                J.corr(fic, ligne, ref, "ID_Prof", "", code, f"ID déduit du nom {r['Professeur']!r}")
        if code not in profs:
            J.rejet(fic, ligne, ref, "Professeur non identifiable", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        jour = ALIAS_JOUR.get(cle_txt(r["Jour"]).rstrip("."))
        if jour and r["Jour"] != JOURS[jour]:
            J.corr(fic, ligne, ref, "Jour", r["Jour"], JOURS[jour], "Jour normalisé")
        hd, hf = parse_heure(r["Heure début"]), parse_heure(r["Heure fin"])
        if hd is not None and not isinstance(r["Heure début"], dt.time):
            J.corr(fic, ligne, ref, "Heure début", r["Heure début"], hfmt(hd), "Heure texte convertie")
        mod = norm_code_module(r["Code module"])
        fil = norm_filiere(r["Filière"])
        typ = TYPES_SEANCE.get(cle_txt(r["Type"]))
        if None in (jour, hd, hf, mod, fil, typ) or hf <= hd:
            J.rejet(fic, ligne, ref, "Jour/heure/module/filière/type invalide", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if mod not in modules or fil not in modules[mod]["filieres"]:
            J.rejet(fic, ligne, ref, f"Module {mod} non rattaché à la filière {fil}", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        cle = (code, jour, round(hd, 2), round(hf, 2), mod, fil, cle_txt(r["Salle"]), typ)
        if cle in vus:
            J.corr(fic, ligne, ref, "(ligne)", "séance identique déjà présente", "supprimée", "Doublon supprimé")
            J.stat(fic, "doublons supprimés")
            continue
        vus.add(cle)
        salle = str(r["Salle"]).strip() if not vide(r["Salle"]) else None
        # Contrôles de conflits (premier arrivé conservé)
        conflit = None
        for s in seances:
            if s["jour"] != jour or not chevauche(hd, hf, s["hd"], s["hf"]):
                continue
            if s["prof"] == code:
                conflit = f"Conflit professeur : {code} a déjà une séance {JOURS[jour]} {hfmt(s['hd'])}-{hfmt(s['hf'])} (ligne {s['ligne']})"
            elif salle and s["salle"] == salle:
                conflit = f"Conflit de salle : {salle} déjà occupée (ligne {s['ligne']})"
            elif s["filiere"] == fil:
                conflit = f"Conflit filière : {fil} a déjà une séance à ce créneau (ligne {s['ligne']})"
            if conflit:
                break
        if conflit:
            J.rejet(fic, ligne, ref, conflit + " - à arbitrer par la scolarité", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if not salle:
            J.avert(fic, ligne, ref, "Salle", "Salle non renseignée (à affecter)")
        modules[mod]["enseignants"].add(code)
        seances.append(dict(ligne=ligne, prof=code, jour=jour, hd=hd, hf=hf, module=mod,
                            filiere=fil, salle=salle, type=typ))
    J.stat(fic, "enregistrements importés", len(seances))
    return seances


# ---------------------------------------------------------------------------
# 5/6. Contrôles et examens
# ---------------------------------------------------------------------------
def traiter_evaluations(src, profs, modules, fic, type_eval, acc):
    lignes = lire(os.path.join(src, fic))
    J.stat(fic, "lignes lues", len(lignes))
    vus = set()
    for ligne, r in lignes:
        ref = str(r["Réf"]).strip().upper()
        if ref in vus:
            J.corr(fic, ligne, ref, "(ligne)", f"référence {ref} déjà présente", "supprimée", "Doublon sur la référence supprimé")
            J.stat(fic, "doublons supprimés")
            continue
        vus.add(ref)
        fil = norm_filiere(r["Filière"])
        if fil and fil != r["Filière"]:
            J.corr(fic, ligne, ref, "Filière", r["Filière"], fil, "Libellé de filière -> code officiel")
        mod = norm_code_module(r["Code module"])
        d = parse_date(r["Date"])
        if d and not isinstance(r["Date"], dt.datetime):
            J.corr(fic, ligne, ref, "Date", r["Date"], d, "Date saisie en texte convertie en date (AAAA-MM-JJ)")
        if d:
            annee_attendue = ANNEE_UNIVERSITAIRE[0] if d.month >= 9 else ANNEE_UNIVERSITAIRE[1]
            if d.year != annee_attendue:
                nd = d.replace(year=annee_attendue)
                J.corr(fic, ligne, ref, "Date", d, nd,
                       f"Année hors année universitaire {ANNEE_UNIVERSITAIRE[0]}-{ANNEE_UNIVERSITAIRE[1]} : faute de frappe corrigée")
                d = nd
        h = parse_heure(r["Heure"])
        duree = parse_duree(r["Durée (min)"])
        if duree and not isinstance(r["Durée (min)"], (int, float)):
            J.corr(fic, ligne, ref, "Durée", r["Durée (min)"], duree, "Durée convertie en minutes")
        if None in (fil, mod, d, h, duree):
            J.rejet(fic, ligne, ref, "Filière/module/date/heure/durée invalide", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if mod not in modules or fil not in modules[mod]["filieres"]:
            J.rejet(fic, ligne, ref, f"Module {mod} non rattaché à la filière {fil}", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if cle_txt(r["Module"]) != cle_txt(modules[mod]["nom"]):
            J.avert(fic, ligne, ref, "Module", f"Intitulé {r['Module']!r} différent du référentiel (code {mod} retenu)")
        surv = []
        for col in ("Surveillant 1", "Surveillant 2"):
            v = r[col]
            if vide(v):
                continue
            c = trouver_prof(v, profs)
            if not c:
                J.avert(fic, ligne, ref, col, f"Surveillant non identifié {v!r}")
                continue
            if str(v).strip().upper() != c:
                J.corr(fic, ligne, ref, col, v, c, "Nom du surveillant -> identifiant professeur")
            surv.append(c)
        debut = dt.datetime.combine(d, dt.time(int(h), int(round((h - int(h)) * 60))))
        fin = debut + dt.timedelta(minutes=duree)
        salle = str(r["Salle"]).strip() if not vide(r["Salle"]) else None
        # Conflits avec les évaluations déjà retenues (contrôles + examens)
        rejet = None
        for e in acc:
            if not chevauche(debut, fin, e["debut"], e["fin"]):
                continue
            if e["filiere"] == fil:
                rejet = f"Conflit filière : {fil} a déjà l'évaluation {e['ref']} à ce créneau"
            elif salle and e["salle"] == salle:
                rejet = f"Conflit de salle : {salle} déjà utilisée par {e['ref']}"
            if rejet:
                break
            for c in list(surv):
                if c in e["surv"]:
                    surv.remove(c)
                    J.corr(fic, ligne, ref, "Surveillants", c, "(retiré)",
                           f"Conflit : {c} surveille déjà {e['ref']} au même créneau - surveillant à réaffecter")
        if rejet:
            J.rejet(fic, ligne, ref, rejet + " - à replanifier", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if not salle:
            J.avert(fic, ligne, ref, "Salle", "Salle non renseignée (à affecter)")
        if len(surv) < 2:
            J.avert(fic, ligne, ref, "Surveillants", f"{len(surv)} surveillant(s) seulement : 2 recommandés")
        acc.append(dict(ref=ref, ligne=ligne, type=type_eval, filiere=fil, module=mod,
                        debut=debut, fin=fin, duree=duree, salle=salle, surv=surv))
        J.stat(fic, "enregistrements importés")


# ---------------------------------------------------------------------------
# 7. Notes
# ---------------------------------------------------------------------------
def filieres_dans_notes(src):
    """Première passe : filière majoritaire par CNE (sert à compléter les étudiants)."""
    res = defaultdict(Counter)
    for _, r in lire(os.path.join(src, "7_notes.xlsx")):
        cne, f = norm_cne(r["CNE"]), norm_filiere(r["Filière"])
        if cne and f:
            res[cne][f] += 1
    return {k: c.most_common(1)[0][0] for k, c in res.items()}


def traiter_notes(src, etu, modules):
    fic = "7_notes.xlsx"
    lignes = lire(os.path.join(src, fic))
    J.stat(fic, "lignes lues", len(lignes))
    brutes = defaultdict(list)
    for ligne, r in lignes:
        cne = norm_cne(r["CNE"])
        ref = cne or f"L{ligne}"
        if cne != r["CNE"]:
            J.corr(fic, ligne, ref, "CNE", r["CNE"], cne, "Espaces supprimés, majuscules")
        mod = norm_code_module(r["Code module"])
        if mod and mod != r["Code module"]:
            J.corr(fic, ligne, ref, "Code module", r["Code module"], mod, "Code module normalisé (Mxx)")
        if cne not in etu:
            J.rejet(fic, ligne, ref, "Étudiant inconnu (CNE absent du fichier étudiants)", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if not mod or mod not in modules:
            J.rejet(fic, ligne, ref, "Module inconnu", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        if etu[cne]["filiere"] not in modules[mod]["filieres"]:
            J.rejet(fic, ligne, ref, f"Module {mod} hors de la filière {etu[cne]['filiere']} de l'étudiant", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        n = dict(ligne=ligne, cne=cne, module=mod)
        erreurs = []
        for col, k in (("Note contrôle", "cc"), ("Note examen", "ex")):
            v, absent, ok = parse_note(r[col])
            if not ok:
                erreurs.append(f"{col} hors barème 0-20 ({r[col]!r})")
            if isinstance(r[col], str) and v is not None:
                J.corr(fic, ligne, ref, col, r[col], v, "Virgule décimale -> nombre")
            if absent:
                J.corr(fic, ligne, ref, col, r[col], "ABS", "Mention d'absence (Absent/abs/ABS) -> case Absent cochée")
            n[k], n[k + "_abs"] = v, absent
        if erreurs:
            J.rejet(fic, ligne, ref, "; ".join(erreurs) + " - à ressaisir par l'enseignant", r.values())
            J.stat(fic, "lignes rejetées")
            continue
        fin = r["Note finale"]
        calc = round(0.4 * (n["cc"] or 0) + 0.6 * (n["ex"] or 0), 2) if n["cc"] is not None and n["ex"] is not None else None
        if isinstance(fin, (int, float)) and (calc is None or abs(fin - calc) > 0.005):
            J.corr(fic, ligne, ref, "Note finale", fin, calc,
                   "Valeur saisie en dur incohérente avec la formule 0,4*CC + 0,6*EX : recalculée par Odoo")
        for k, lib in (("cc", "Note contrôle"), ("ex", "Note examen")):
            if n[k] is None and not n[k + "_abs"]:
                J.avert(fic, ligne, ref, lib, "Note manquante : note finale non calculable (à saisir)")
        brutes[(cne, mod)].append(n)

    notes = []
    for (cne, mod), lst in brutes.items():
        if len(lst) == 1:
            notes.append(lst[0])
            continue
        sig = {(x["cc"], x["ex"], x["cc_abs"], x["ex_abs"]) for x in lst}
        if len(sig) == 1:
            notes.append(lst[0])
            for x in lst[1:]:
                J.corr(fic, x["ligne"], cne, "(ligne)", f"doublon identique de la ligne {lst[0]['ligne']}", "supprimée",
                       "Doublon (étudiant, module) identique supprimé")
                J.stat(fic, "doublons supprimés")
        else:
            for x in lst:
                J.rejet(fic, x["ligne"], cne,
                        f"Doublon contradictoire pour {mod} (lignes {', '.join(str(y['ligne']) for y in lst)}) - à arbitrer",
                        [x["cne"], x["module"], x["cc"], x["ex"]])
                J.stat(fic, "lignes rejetées")
    J.stat(fic, "enregistrements importés", len(notes))
    return notes


# ---------------------------------------------------------------------------
# Écriture des CSV d'import Odoo
# ---------------------------------------------------------------------------
def xid(prefixe, code):
    return f"ensiasd_{prefixe}_{slug(code)}"


def ecrire_csv(chemin, entetes, lignes):
    df = pd.DataFrame(list(lignes), columns=entetes, dtype=object)
    df.to_csv(chemin, index=False, encoding="utf-8", lineterminator="\r\n")


def fnum(x):
    return "" if x is None else (f"{x:g}" if isinstance(x, float) else str(x))


def etat_note(valeur, absent):
    """Valeur du champ Odoo cc_state / exam_state."""
    return "absent" if absent else ("graded" if valeur is not None else "pending")


def exporter(sortie, profs, filieres, modules, etu, seances, evals, notes):
    deps = sorted({p["departement"] for p in profs.values() if p["departement"]})
    ecrire_csv(os.path.join(sortie, "01_hr.department.csv"), ["id", "name"],
               [[xid("dep", d), d] for d in deps])

    ecrire_csv(os.path.join(sortie, "02_hr.employee.csv"),
               ["id", "name", "ensiasd_is_teacher", "ensiasd_code", "ensiasd_grade", "job_title",
                "department_id/id", "work_email", "mobile_phone", "ensiasd_hire_date"],
               [[xid("prof", c), f"{p['prenom']} {p['nom']}", "True", c, p["grade"] or "",
                 GRADES.get(p["grade"], "Enseignant-chercheur"),
                 xid("dep", p["departement"]) if p["departement"] else "", p["email"] or "",
                 p["tel"] or "", p["date_recrutement"].isoformat() if p["date_recrutement"] else ""]
                for c, p in profs.items()])

    ecrire_csv(os.path.join(sortie, "03_ensiasd.filiere.csv"),
               ["id", "code", "name", "coordinator_id/id"],
               [[xid("fil", f["code"]), f["code"], f["nom"], xid("prof", f["coordinateur"])]
                for f in filieres.values()])

    ecrire_csv(os.path.join(sortie, "04_ensiasd.module.csv"),
               ["id", "code", "name", "semester", "hours", "coefficient", "responsible_id/id",
                "teacher_ids/id", "filiere_ids/id"],
               [[xid("mod", m["code"]), m["code"], m["nom"], m["semestre"], fnum(m["volume"]), fnum(m["coef"]),
                 xid("prof", m["responsable"]) if m["responsable"] else "",
                 ",".join(xid("prof", c) for c in sorted(m["enseignants"])),
                 ",".join(xid("fil", f) for f in m["filieres"])]
                for m in modules.values()])

    ecrire_csv(os.path.join(sortie, "05_res.partner_etudiants.csv"),
               ["id", "name", "ensiasd_is_student", "ensiasd_cne", "ensiasd_cin", "ensiasd_gender",
                "ensiasd_birthdate", "email", "phone", "street", "city", "country_id/id",
                "ensiasd_filiere_id/id", "ensiasd_enrollment_date"],
               [[xid("etu", c), f"{e['nom']} {e['prenom']}", "True", c, e["cin"] or "", e["sexe"] or "",
                 e["naissance"].isoformat() if e["naissance"] else "", e["email"] or "", e["tel"] or "",
                 e["adresse"] or "", e["ville"] or "", "base.ma",
                 xid("fil", e["filiere"]) if e["filiere"] else "",
                 e["inscription"].isoformat() if e["inscription"] else ""]
                for c, e in etu.items()])

    ecrire_csv(os.path.join(sortie, "06_ensiasd.seance.csv"),
               ["id", "teacher_id/id", "module_id/id", "filiere_id/id", "weekday", "hour_start",
                "hour_end", "room", "session_type"],
               [[f"ensiasd_seance_l{s['ligne']}", xid("prof", s["prof"]), xid("mod", s["module"]),
                 xid("fil", s["filiere"]), s["jour"], fnum(round(s["hd"], 4)), fnum(round(s["hf"], 4)),
                 s["salle"] or "", s["type"]] for s in seances])

    ecrire_csv(os.path.join(sortie, "07_ensiasd.evaluation.csv"),
               ["id", "name", "evaluation_type", "filiere_id/id", "module_id/id", "date_start",
                "duration", "room", "supervisor_ids/id"],
               [[xid("eval", e["ref"]), e["ref"], e["type"], xid("fil", e["filiere"]), xid("mod", e["module"]),
                 e["debut"].strftime("%Y-%m-%d %H:%M:%S"), str(e["duree"]), e["salle"] or "",
                 ",".join(xid("prof", c) for c in e["surv"])] for e in evals])

    ecrire_csv(os.path.join(sortie, "08_ensiasd.note.csv"),
               ["id", "student_id/id", "module_id/id", "grade_cc", "cc_state", "grade_exam", "exam_state"],
               [[f"ensiasd_note_{slug(n['cne'])}_{slug(n['module'])}", xid("etu", n["cne"]), xid("mod", n["module"]),
                 fnum(n["cc"]), etat_note(n["cc"], n["cc_abs"]),
                 fnum(n["ex"]), etat_note(n["ex"], n["ex_abs"])] for n in notes])


MAPPING = [
    ("1_etudiants", "CNE", "res.partner", "ensiasd_cne", "Clé unique ; espaces supprimés, majuscules"),
    ("1_etudiants", "CIN", "res.partner", "ensiasd_cin", "Majuscules"),
    ("1_etudiants", "Nom + Prénom", "res.partner", "name", "« NOM Prénom »"),
    ("1_etudiants", "Sexe", "res.partner", "ensiasd_gender", "M/H/Homme -> m ; F/Femme/féminin -> f"),
    ("1_etudiants", "Date de naissance", "res.partner", "ensiasd_birthdate", "8 formats -> AAAA-MM-JJ"),
    ("1_etudiants", "Email", "res.partner", "email", "Correction ',' et '@@' ; génération si absent"),
    ("1_etudiants", "Téléphone", "res.partner", "phone", "Format +212XXXXXXXXX"),
    ("1_etudiants", "Adresse / Ville", "res.partner", "street / city", "Référentiel des villes (correction floue)"),
    ("1_etudiants", "Filière", "res.partner", "ensiasd_filiere_id", "Libellés -> code ; déduite des notes si vide"),
    ("1_etudiants", "Date d'inscription", "res.partner", "ensiasd_enrollment_date", ""),
    ("2_professeurs", "ID_Prof", "hr.employee", "ensiasd_code", "Clé unique ; doublons fusionnés"),
    ("2_professeurs", "Nom + Prénom", "hr.employee", "name", "« Prénom NOM »"),
    ("2_professeurs", "Email / Téléphone", "hr.employee", "work_email / mobile_phone", ""),
    ("2_professeurs", "Grade", "hr.employee", "ensiasd_grade + job_title", "PA / PH / PES"),
    ("2_professeurs", "Département", "hr.department", "name", "Création des départements"),
    ("2_professeurs", "Date de recrutement", "hr.employee", "ensiasd_hire_date", ""),
    ("2_professeurs", "Modules enseignés", "ensiasd.module", "teacher_ids", "Complété par l'emploi du temps"),
    ("3_modules_filieres", "Filieres", "ensiasd.filiere", "code, name, coordinator_id", ""),
    ("3_modules_filieres", "Modules", "ensiasd.module", "code, name, semester, hours, coefficient, responsible_id, filiere_ids",
     "1 enregistrement par code module, rattaché à N filières"),
    ("4_horaires", "toutes colonnes", "ensiasd.seance", "teacher_id, module_id, filiere_id, weekday, hour_start, hour_end, room, session_type",
     "Colonne « Professeur » redondante supprimée"),
    ("5_controles / 6_examens", "toutes colonnes", "ensiasd.evaluation",
     "name, evaluation_type, filiere_id, module_id, date_start, duration, room, supervisor_ids",
     "Contrôles et examens fusionnés dans un même modèle ; événement Calendrier créé automatiquement"),
    ("7_notes", "CNE, Code module, notes", "ensiasd.note", "student_id, module_id, grade_cc, cc_state, grade_exam, exam_state",
     "Nom/Prénom/Filière redondants supprimés ; note finale recalculée (champ calculé)"),
]


def ecrire_rapport(sortie):
    wb = openpyxl.Workbook()
    entete_style = Font(bold=True, color="FFFFFF")
    fond = PatternFill("solid", fgColor="1F4E78")

    def feuille(titre, entetes, lignes, largeurs):
        ws = wb.create_sheet(titre)
        ws.append(entetes)
        for c in ws[1]:
            c.font, c.fill = entete_style, fond
            c.alignment = Alignment(vertical="center", wrap_text=True)
        for l in lignes:
            ws.append(l)
        for i, w in enumerate(largeurs, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        return ws

    wb.remove(wb.active)
    corr = pd.DataFrame(J.corrections, columns=["fichier", "ligne", "ref", "champ", "avant", "apres",
                                                "regle", "categorie"])
    lignes_corrigees = corr.groupby("fichier")["ligne"].nunique()
    nb_corrections = corr.groupby("fichier").size()
    synth = []
    for fic, st in J.stats.items():
        synth.append([fic, st["lignes lues"], st["doublons supprimés"], st["lignes rejetées"],
                      int(lignes_corrigees.get(fic, 0)), int(nb_corrections.get(fic, 0)),
                      st["enregistrements importés"]])
    tot = ["TOTAL"] + [sum(r[i] for r in synth) for i in range(1, 7)]
    feuille("Synthèse", ["Fichier", "Lignes lues", "Doublons supprimés", "Lignes rejetées",
                         "Lignes corrigées", "Corrections (champs)", "Enregistrements importés"],
            synth + [tot], [38, 12, 12, 12, 12, 14, 16])
    feuille("Corrections", ["Fichier", "Ligne Excel", "Référence", "Champ", "Valeur avant", "Valeur après",
                            "Catégorie", "Règle appliquée"],
            [[c["fichier"], c["ligne"], c["ref"], c["champ"], c["avant"], c["apres"], c["categorie"], c["regle"]]
             for c in J.corrections],
            [30, 10, 14, 20, 30, 30, 20, 70])
    par_regle = (corr.assign(regle=corr["regle"].str.replace(r"'[^']*'", "'...'", regex=True))
                 .groupby(["categorie", "regle"]).size().reset_index(name="nombre")
                 .sort_values(["categorie", "nombre"], ascending=[True, False], kind="stable"))
    feuille("Corrections par règle", ["Catégorie", "Règle", "Nombre"],
            [[r.categorie, r.regle, int(r.nombre)] for r in par_regle.itertuples(index=False)],
            [22, 90, 10])
    feuille("Rejets", ["Fichier", "Ligne Excel", "Référence", "Motif du rejet", "Données d'origine"],
            [[r["fichier"], r["ligne"], r["ref"], r["motif"], r["donnees"]] for r in J.rejets],
            [30, 10, 14, 80, 90])
    feuille("Avertissements", ["Fichier", "Ligne Excel", "Référence", "Champ", "Message"],
            [[a["fichier"], a["ligne"], a["ref"], a["champ"], a["message"]] for a in J.avertissements],
            [30, 10, 14, 20, 80])
    feuille("Mapping", ["Fichier source", "Colonne(s) source", "Modèle Odoo", "Champ(s) Odoo", "Transformation"],
            [list(m) for m in MAPPING], [22, 24, 18, 60, 70])
    feuille("Ordre d'import", ["Ordre", "Fichier CSV", "Modèle Odoo", "Menu Odoo"],
            [[1, "01_hr.department.csv", "hr.department", "Employés > Configuration > Départements"],
             [2, "02_hr.employee.csv", "hr.employee", "Employés"],
             [3, "03_ensiasd.filiere.csv", "ensiasd.filiere", "Scolarité > Configuration > Filières"],
             [4, "04_ensiasd.module.csv", "ensiasd.module", "Scolarité > Configuration > Modules"],
             [5, "05_res.partner_etudiants.csv", "res.partner", "Scolarité > Étudiants"],
             [6, "06_ensiasd.seance.csv", "ensiasd.seance", "Scolarité > Emploi du temps"],
             [7, "07_ensiasd.evaluation.csv", "ensiasd.evaluation", "Scolarité > Contrôles et examens"],
             [8, "08_ensiasd.note.csv", "ensiasd.note", "Scolarité > Notes"]],
            [8, 32, 20, 50])
    wb.save(os.path.join(sortie, "rapport_qualite_migration.xlsx"))
    return synth, tot


def main():
    ici = os.path.dirname(os.path.abspath(__file__))
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ici, "donnees_source")
    sortie = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ici, "sortie")
    os.makedirs(sortie, exist_ok=True)

    filieres, modules = traiter_modules(src)
    modules_par_nom = {cle_txt(m["nom"]): c for c, m in modules.items()}
    profs = traiter_professeurs(src, modules_par_nom)
    for c, p in profs.items():  # modules déclarés dans le fichier professeurs
        for m in p["modules"]:
            if m in modules:
                modules[m]["enseignants"].add(c)
    for m in modules.values():
        if m["responsable"]:
            m["enseignants"].add(m["responsable"])
    etu = traiter_etudiants(src, filieres_dans_notes(src))
    seances = traiter_horaires(src, profs, modules)
    evals = []
    traiter_evaluations(src, profs, modules, "5_calendrier_controles.xlsx", "controle", evals)
    traiter_evaluations(src, profs, modules, "6_calendrier_examens.xlsx", "examen", evals)
    notes = traiter_notes(src, etu, modules)

    exporter(sortie, profs, filieres, modules, etu, seances, evals, notes)
    synth, tot = ecrire_rapport(sortie)

    print(f"{'Fichier':38} {'lues':>5} {'doubl.':>6} {'rejet.':>6} {'corr.':>6} {'import.':>7}")
    for r in synth + [tot]:
        print(f"{r[0]:38} {r[1]:>5} {r[2]:>6} {r[3]:>6} {r[4]:>6} {r[6]:>7}")
    print(f"\n{len(J.corrections)} corrections, {len(J.rejets)} rejets, {len(J.avertissements)} avertissements")
    print("Par catégorie :", dict(Counter(c["categorie"] for c in J.corrections)))
    print(f"CSV et rapport écrits dans : {sortie}")


if __name__ == "__main__":
    main()
