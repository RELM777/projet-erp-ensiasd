#!/usr/bin/env python3
"""
Évaluation automatique des résumés IA générés dans Odoo.

Pour chaque cours dont le résumé est généré (ensiasd.cours, état « Généré ») et dont le
nom de fichier correspond à une référence de ./references/<nom>.json :
  - ROUGE-1 F1 et ROUGE-L F1 par rapport à un résumé de référence rédigé à la main ;
  - rappel des faits clés : part des notions attendues retrouvées dans le résumé ;
  - taux de compression, couverture des mots-clés et note enseignant (lus dans Odoo).

Usage :
    python3 evaluer_resumes.py --db ensiasd --password admin [--url http://localhost:8069]
    python3 evaluer_resumes.py --dossier resumes/      # fichiers <nom>.txt ou .html, hors Odoo

Sorties : tableau à l'écran + resultats_evaluation.csv (à recopier dans le rapport).
"""
import argparse
import csv
import html
import json
import os
import re
import unicodedata
import xmlrpc.client

ICI = os.path.dirname(os.path.abspath(__file__))
MOTS_VIDES = set("""a au aux avec ce ces dans de des du elle en est et il ils la le les leur mais ne ni
nous on ou par pas pour qu que qui sa se ses son sont sur un une vous y l d c s n qu ainsi cette
plus peut entre comme tout tous elles""".split())


def normaliser(texte):
    texte = "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")
    return texte


def jetons(texte):
    return [m for m in re.findall(r"[a-z0-9]+", normaliser(texte)) if m not in MOTS_VIDES]


def html_vers_texte(contenu):
    contenu = re.sub(r"<p class=\"text-muted small\">.*?</p>", " ", contenu, flags=re.S)  # mention finale
    return html.unescape(re.sub(r"<[^>]+>", " ", contenu))


def f1(precision, rappel):
    return 2 * precision * rappel / (precision + rappel) if precision + rappel else 0.0


def rouge_1(candidat, reference):
    c, r = jetons(candidat), jetons(reference)
    if not c or not r:
        return 0.0
    from collections import Counter
    commun = sum((Counter(c) & Counter(r)).values())
    return f1(commun / len(c), commun / len(r))


def rouge_l(candidat, reference):
    c, r = jetons(candidat), jetons(reference)
    if not c or not r:
        return 0.0
    precedent = [0] * (len(r) + 1)
    for x in c:
        courant = [0]
        for j, y in enumerate(r, start=1):
            courant.append(precedent[j - 1] + 1 if x == y else max(precedent[j], courant[j - 1]))
        precedent = courant
    lcs = precedent[-1]
    return f1(lcs / len(c), lcs / len(r))


def rappel_faits(resume, faits):
    texte = normaliser(resume)
    trouves = [any(normaliser(v) in texte for v in variantes) for variantes in faits]
    manquants = [variantes[0] for variantes, ok in zip(faits, trouves) if not ok]
    return 100.0 * sum(trouves) / len(faits), manquants


def charger_references():
    dossier = os.path.join(ICI, "references")
    return {os.path.splitext(f)[0]: json.load(open(os.path.join(dossier, f), encoding="utf-8"))
            for f in os.listdir(dossier) if f.endswith(".json")}


def depuis_odoo(args):
    common = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/common")
    uid = common.authenticate(args.db, args.user, args.password, {})
    if not uid:
        raise SystemExit("Authentification refusée.")
    models = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/object", allow_none=True)
    champs = ["name", "document_name", "summary", "summary_model", "summary_method", "compression_ratio",
              "keyword_coverage", "generation_time", "eval_score", "eval_hallucination"]
    for c in models.execute_kw(args.db, uid, args.password, "ensiasd.cours", "search_read",
                               [[("summary_state", "=", "done")]], {"fields": champs}):
        yield os.path.splitext(c["document_name"] or "")[0], html_vers_texte(c["summary"] or ""), c


def depuis_dossier(dossier):
    for f in sorted(os.listdir(dossier)):
        if f.endswith((".txt", ".html", ".md")):
            contenu = open(os.path.join(dossier, f), encoding="utf-8").read()
            yield os.path.splitext(f)[0], html_vers_texte(contenu) if f.endswith(".html") else contenu, {}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://localhost:8069")
    p.add_argument("--db")
    p.add_argument("--user", default="admin")
    p.add_argument("--password")
    p.add_argument("--dossier", help="Évaluer des résumés enregistrés en fichiers au lieu d'Odoo")
    args = p.parse_args()
    refs = charger_references()
    source = depuis_dossier(args.dossier) if args.dossier else depuis_odoo(args)

    lignes = []
    for cle, resume, meta in source:
        if cle not in refs:
            print(f"(ignoré : aucune référence pour « {cle} »)")
            continue
        ref = refs[cle]
        faits, manquants = rappel_faits(resume, ref["faits"])
        lignes.append({
            "cours": cle,
            "modele": meta.get("summary_model", ""),
            "methode": meta.get("summary_method", ""),
            "mots_resume": len(resume.split()),
            "rouge1_f1": round(rouge_1(resume, ref["reference"]), 3),
            "rougeL_f1": round(rouge_l(resume, ref["reference"]), 3),
            "rappel_faits_%": round(faits, 1),
            "faits_manquants": ", ".join(manquants),
            "compression_%": meta.get("compression_ratio", ""),
            "couverture_mots_cles_%": meta.get("keyword_coverage", ""),
            "duree_s": meta.get("generation_time", ""),
            "note_enseignant_/5": meta.get("eval_score", ""),
            "hallucination": meta.get("eval_hallucination", ""),
        })
    if not lignes:
        raise SystemExit("Aucun résumé à évaluer (générez d'abord les résumés des cours d'exemple).")
    sortie = os.path.join(ICI, "resultats_evaluation.csv")
    with open(sortie, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)
    print(f"\n{'Cours':28} {'ROUGE-1':>8} {'ROUGE-L':>8} {'Faits %':>8} {'Mots':>6}  Faits manquants")
    for l in lignes:
        print(f"{l['cours']:28} {l['rouge1_f1']:>8} {l['rougeL_f1']:>8} {l['rappel_faits_%']:>8} "
              f"{l['mots_resume']:>6}  {l['faits_manquants'] or '-'}")
    print(f"\nRésultats écrits dans {sortie}")


if __name__ == "__main__":
    main()
