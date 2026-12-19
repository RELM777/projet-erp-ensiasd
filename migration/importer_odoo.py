#!/usr/bin/env python3
"""
Import automatique des CSV produits par migrer.py dans Odoo 20 (API XML-RPC).

Alternative à l'import manuel par l'interface (bouton « Importer des enregistrements »).
Utilise la même méthode `load` que l'assistant d'import : les identifiants externes
(colonne `id` et colonnes `.../id`) relient les fichiers entre eux et rendent
l'import ré-exécutable sans créer de doublons.

Usage :
    python3 importer_odoo.py --url http://localhost:8069 --db ensiasd \
        --user admin --password admin [--dossier sortie]

Le mot de passe peut aussi être une clé API (Préférences > Sécurité du compte).
"""
import argparse
import csv
import os
import sys
import xmlrpc.client

ORDRE = [
    ("01_hr.department.csv", "hr.department"),
    ("02_hr.employee.csv", "hr.employee"),
    ("03_ensiasd.filiere.csv", "ensiasd.filiere"),
    ("04_ensiasd.module.csv", "ensiasd.module"),
    ("05_res.partner_etudiants.csv", "res.partner"),
    ("06_ensiasd.seance.csv", "ensiasd.seance"),
    ("07_ensiasd.evaluation.csv", "ensiasd.evaluation"),
    ("08_ensiasd.note.csv", "ensiasd.note"),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://localhost:8069")
    p.add_argument("--db", required=True)
    p.add_argument("--user", default="admin")
    p.add_argument("--password", required=True)
    p.add_argument("--dossier", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "sortie"))
    p.add_argument("--tz", default="Africa/Casablanca",
                   help="Fuseau des dates/heures des CSV (converties en UTC par Odoo)")
    args = p.parse_args()

    common = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/common")
    uid = common.authenticate(args.db, args.user, args.password, {})
    if not uid:
        sys.exit("Authentification refusée : vérifiez la base, l'utilisateur et le mot de passe.")
    models = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/object", allow_none=True)
    contexte = {"tz": args.tz, "tracking_disable": True}

    total_ok, total_err = 0, 0
    for fichier, modele in ORDRE:
        chemin = os.path.join(args.dossier, fichier)
        with open(chemin, encoding="utf-8") as f:
            lignes = list(csv.reader(f))
        champs, donnees = lignes[0], lignes[1:]
        res = models.execute_kw(args.db, uid, args.password, modele, "load", [champs, donnees],
                                {"context": contexte})
        erreurs = [m for m in res.get("messages", []) if m.get("type") == "error"]
        ids = res.get("ids") or []
        if erreurs:
            total_err += len(erreurs)
            print(f"[ERREUR] {fichier:32} -> {modele:20} : import annulé pour ce fichier")
            for m in erreurs[:10]:
                ligne = (m.get("record") or 0) + 2
                print(f"         ligne {ligne} : {m.get('message')}")
        else:
            total_ok += len(ids)
            print(f"[OK]     {fichier:32} -> {modele:20} : {len(ids)} enregistrement(s)")
    print(f"\nTotal : {total_ok} enregistrements importés, {total_err} erreur(s).")
    sys.exit(1 if total_err else 0)


if __name__ == "__main__":
    main()
