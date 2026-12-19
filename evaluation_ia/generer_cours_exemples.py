#!/usr/bin/env python3
"""Génère 3 supports de cours PDF d'exemple pour tester et évaluer le résumé IA.

Usage : python3 generer_cours_exemples.py   (dépendance : reportlab)
"""
import os

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

COURS = {
    "M03_introduction_aux_ERP.pdf": ("ERP et systèmes d'information - Chapitre 1 : Introduction aux ERP", [
        ("1. Définition", [
            "Un ERP (Enterprise Resource Planning, ou progiciel de gestion intégré) est un logiciel qui "
            "regroupe dans une base de données unique l'ensemble des fonctions de gestion d'une organisation : "
            "finance, achats, ventes, stocks, production, ressources humaines.",
            "Le principe fondamental est l'unicité de la donnée : une information saisie une seule fois est "
            "immédiatement disponible pour tous les services, ce qui supprime les doubles saisies et les "
            "incohérences entre fichiers.",
        ]),
        ("2. Caractéristiques d'un ERP", [
            "Un ERP est modulaire : l'entreprise installe uniquement les modules dont elle a besoin, puis en "
            "ajoute d'autres au fil du temps. Les modules partagent un référentiel commun (clients, articles, "
            "employés) et un même moteur de workflow.",
            "Un ERP est paramétrable : on l'adapte aux processus de l'entreprise par configuration (règles, "
            "droits d'accès, séquences, rapports) avant d'envisager du développement spécifique.",
            "Enfin, un ERP assure la traçabilité : chaque opération est historisée avec son auteur et sa date.",
        ]),
        ("3. Avantages et limites", [
            "Les avantages attendus sont la fiabilité des données, la réduction des délais de traitement, "
            "la vision consolidée pour la direction et la standardisation des processus.",
            "Les limites sont le coût du projet (licences, intégration, formation), la rigidité de certains "
            "processus standards et la résistance au changement des utilisateurs.",
        ]),
        ("4. Le cycle de vie d'un projet ERP", [
            "Un projet ERP suit généralement les étapes suivantes : cadrage et analyse des besoins, choix de la "
            "solution, conception, paramétrage, développements spécifiques, migration des données, tests et "
            "recette, puis déploiement accompagné de la conduite du changement.",
            "La migration des données est souvent sous-estimée : il faut nettoyer les fichiers existants, "
            "définir les correspondances (mapping) entre anciens et nouveaux champs, importer, puis contrôler "
            "la qualité des données importées.",
            "Odoo est un exemple d'ERP open source, organisé en applications (Ventes, Contacts, Employés, "
            "Calendrier, eLearning...) que l'on peut étendre par des modules personnalisés écrits en Python.",
        ]),
    ]),
    "M04_regression_lineaire.pdf": ("Machine Learning - Chapitre 2 : Régression linéaire", [
        ("1. Le modèle", [
            "La régression linéaire est une méthode d'apprentissage supervisé qui prédit une variable cible "
            "continue y comme une combinaison linéaire de variables explicatives x1, ..., xp : "
            "y = b0 + b1 x1 + ... + bp xp + e, où e est l'erreur.",
            "Les coefficients b sont estimés par la méthode des moindres carrés ordinaires, qui minimise la "
            "somme des carrés des résidus, c'est-à-dire des écarts entre valeurs observées et valeurs prédites.",
        ]),
        ("2. Hypothèses", [
            "Le modèle suppose une relation linéaire, des erreurs indépendantes, de variance constante "
            "(homoscédasticité) et de moyenne nulle. La multicolinéarité entre variables explicatives rend "
            "les coefficients instables et difficiles à interpréter.",
        ]),
        ("3. Évaluation du modèle", [
            "Le coefficient de détermination R2 mesure la part de la variance de y expliquée par le modèle ; "
            "il vaut 1 pour un ajustement parfait.",
            "L'erreur quadratique moyenne (MSE) et sa racine (RMSE) mesurent l'erreur de prédiction dans "
            "l'unité de la cible. Ces mesures doivent être calculées sur des données de test, jamais sur les "
            "seules données d'entraînement.",
            "La validation croisée en k blocs estime l'erreur de généralisation : on entraîne k fois le modèle "
            "en réservant à chaque fois un bloc différent pour le test.",
        ]),
        ("4. Régularisation", [
            "Le surapprentissage apparaît lorsque le modèle s'ajuste au bruit des données d'entraînement et "
            "généralise mal. La régularisation ajoute une pénalité sur la taille des coefficients.",
            "La régression Ridge pénalise la norme L2 des coefficients : elle les réduit sans les annuler. "
            "La régression Lasso pénalise la norme L1 : elle peut annuler certains coefficients et réalise "
            "ainsi une sélection de variables. L'hyperparamètre lambda règle la force de la pénalité et se "
            "choisit par validation croisée.",
        ]),
    ]),
    "M08_cryptographie.pdf": ("Cryptographie - Chapitre 3 : Chiffrement symétrique et asymétrique", [
        ("1. Objectifs de la cryptographie", [
            "La cryptographie vise quatre objectifs : la confidentialité (seul le destinataire lit le message), "
            "l'intégrité (le message n'a pas été modifié), l'authentification (l'émetteur est bien celui qu'il "
            "prétend être) et la non-répudiation (l'émetteur ne peut pas nier avoir envoyé le message).",
        ]),
        ("2. Chiffrement symétrique", [
            "Dans le chiffrement symétrique, la même clé secrète sert à chiffrer et à déchiffrer. AES "
            "(Advanced Encryption Standard) est l'algorithme de référence ; il chiffre des blocs de 128 bits "
            "avec des clés de 128, 192 ou 256 bits.",
            "Le chiffrement symétrique est rapide, mais pose le problème de la distribution des clés : les "
            "deux parties doivent partager la clé secrète par un canal sûr.",
        ]),
        ("3. Chiffrement asymétrique", [
            "Le chiffrement asymétrique utilise une paire de clés : une clé publique, diffusée librement, et "
            "une clé privée, gardée secrète. Un message chiffré avec la clé publique ne peut être déchiffré "
            "qu'avec la clé privée correspondante.",
            "RSA repose sur la difficulté de factoriser le produit de deux grands nombres premiers. "
            "Le chiffrement asymétrique est beaucoup plus lent que le chiffrement symétrique.",
        ]),
        ("4. Combinaison et signature", [
            "En pratique, on combine les deux approches (chiffrement hybride) : une clé de session symétrique "
            "est échangée grâce au chiffrement asymétrique, puis les données sont chiffrées en AES. "
            "C'est le principe de TLS.",
            "La signature numérique utilise la clé privée de l'émetteur pour signer une empreinte (hash) du "
            "message ; toute personne peut la vérifier avec la clé publique. Elle garantit l'intégrité, "
            "l'authentification et la non-répudiation. Une fonction de hachage comme SHA-256 produit "
            "l'empreinte.",
        ]),
    ]),
}


def main():
    dossier = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cours_exemples")
    os.makedirs(dossier, exist_ok=True)
    styles = getSampleStyleSheet()
    for fichier, (titre, sections) in COURS.items():
        doc = SimpleDocTemplate(os.path.join(dossier, fichier), pagesize=A4,
                                leftMargin=2 * cm, rightMargin=2 * cm, title=titre)
        story = [Paragraph(titre, styles["Title"]), Spacer(1, 12)]
        for i, (section, paragraphes) in enumerate(sections):
            if i == 2:
                story.append(PageBreak())
            story.append(Paragraph(section, styles["Heading2"]))
            story += [Paragraph(p, styles["BodyText"]) for p in paragraphes]
        doc.build(story)
        print("écrit :", fichier)


if __name__ == "__main__":
    main()
