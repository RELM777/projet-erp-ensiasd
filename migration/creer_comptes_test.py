#!/usr/bin/env python3
"""
Crée (ou remet à jour) les comptes de test enseignant et étudiant.

À lancer APRÈS l'installation du module et l'import des données (importer_odoo.py) :

    python3 creer_comptes_test.py --url http://localhost:8069 --db ensiasd \
        --user <login administrateur> --password <mot de passe administrateur>

Comptes obtenus (mot de passe de TEST, à changer avant toute mise en production) :

    Rôle         Identifiant                       Mot de passe
    Enseignant   rachid.o@uiz.ac.ma                admin123   (Rachid OUHAMMOU, module M04)
    Étudiant     anas.aboulkacem@edu.uiz.ac.ma     admin123   (Anas ABOULKACEM, filière IL)

L'administrateur reste le compte choisi à la création de la base.
Le script est ré-exécutable : un compte existant garde ses données, seul son mot de passe
est remis à la valeur ci-dessus.
"""
import argparse
import sys
import xmlrpc.client

ENSEIGNANT = {"code": "P04", "password": "admin123"}      # Rachid OUHAMMOU
ETUDIANT = {"cne": "D131861935", "password": "admin123"}     # Anas ABOULKACEM


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://localhost:8069")
    p.add_argument("--db", required=True)
    p.add_argument("--user", default="admin")
    p.add_argument("--password", required=True, help="Mot de passe de l'administrateur de la base")
    args = p.parse_args()

    common = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/common")
    uid = common.authenticate(args.db, args.user, args.password, {})
    if not uid:
        sys.exit("Authentification refusée : vérifiez la base, l'utilisateur et le mot de passe.")
    models = xmlrpc.client.ServerProxy(f"{args.url}/xmlrpc/2/object", allow_none=True)

    def call(model, method, *a, **kw):
        return models.execute_kw(args.db, uid, args.password, model, method, list(a), kw)

    resultats = []

    # 1. Enseignant : compte créé par le bouton du module, relié à la fiche employé
    emp = call("hr.employee", "search_read", [("ensiasd_code", "=", ENSEIGNANT["code"])],
               fields=["name", "user_id"], limit=1)
    if not emp:
        sys.exit(f"Enseignant {ENSEIGNANT['code']} introuvable : importez d'abord les données.")
    if not emp[0]["user_id"]:
        call("hr.employee", "action_ensiasd_create_user", [emp[0]["id"]])
        emp = call("hr.employee", "read", [emp[0]["id"]], fields=["name", "user_id"])
    user_id = emp[0]["user_id"][0]
    call("res.users", "write", [user_id], {"password": ENSEIGNANT["password"]})
    login = call("res.users", "read", [user_id], fields=["login"])[0]["login"]
    resultats.append((f"Enseignant ({emp[0]['name']})", login, ENSEIGNANT["password"]))

    # 2. Étudiant : compte créé par le bouton du module, relié à la fiche contact
    etu = call("res.partner", "search_read", [("ensiasd_cne", "=", ETUDIANT["cne"])],
               fields=["name", "user_ids"], limit=1)
    if not etu:
        sys.exit(f"Étudiant {ETUDIANT['cne']} introuvable : importez d'abord les données.")
    if not etu[0]["user_ids"]:
        call("res.partner", "action_ensiasd_create_user", [etu[0]["id"]])
        etu = call("res.partner", "read", [etu[0]["id"]], fields=["name", "user_ids"])
    user_id = etu[0]["user_ids"][0]
    call("res.users", "write", [user_id], {"password": ETUDIANT["password"]})
    login = call("res.users", "read", [user_id], fields=["login"])[0]["login"]
    resultats.append((f"Étudiant ({etu[0]['name']})", login, ETUDIANT["password"]))

    print("Comptes de test prêts :")
    for role, login, mdp in resultats:
        print(f"  {role:<35} {login:<35} {mdp}")


if __name__ == "__main__":
    main()
