# ERP Odoo 20 – Système de gestion de l'ENSIASD Taroudant

Projet de fin de module ERP : remplacement des 7 fichiers Excel de la scolarité par Odoo 20,
avec un module personnalisé de **résumé de cours par IA (Google Gemini)**.

```
projet_erp_ensiasd/
├── odoo_addons/ensiasd_scolarite/   Module Odoo 20 personnalisé (à copier dans le dossier addons)
├── migration/
│   ├── donnees_source/              Les 7 fichiers Excel d'origine (avec leurs imperfections)
│   ├── migrer.py                    Nettoyage + mapping + génération des CSV d'import
│   ├── importer_odoo.py             Import automatique des CSV dans Odoo (XML-RPC)
│   ├── creer_comptes_test.py        Comptes de test enseignant et étudiant
│   └── sortie/                      CSV prêts à importer + rapport_qualite_migration.xlsx
└── evaluation_ia/
    ├── cours_exemples/              3 supports PDF de test (ERP, Machine Learning, Cryptographie)
    ├── references/                  Résumés de référence + faits attendus par cours
    ├── generer_cours_exemples.py    Régénère les PDF d'exemple
    └── evaluer_resumes.py           ROUGE-1, ROUGE-L, rappel des faits clés -> resultats_evaluation.csv
```

## 1. Installer le module

1. Copier le dossier `odoo_addons/ensiasd_scolarite` dans un dossier déclaré dans `addons_path`
   (ou ajouter `.../odoo_addons` à `addons_path` dans `odoo.conf`).
2. Redémarrer Odoo, activer le mode développeur, **Applications > Mettre à jour la liste des applications**.
3. Installer **Scolarité ENSIASD**. Les modules standards Contacts, Employés, Calendrier et Discussion
   s'installent automatiquement (dépendances).
4. Dans les **Préférences** de l'administrateur, régler le fuseau horaire sur `Africa/Casablanca`.

Aucune bibliothèque Python supplémentaire : le module utilise `requests` et `pypdf`, déjà requis par Odoo.

## 2. Migrer les données

```bash
cd migration
pip install pandas openpyxl
python3 migrer.py                       # lit donnees_source/, écrit sortie/
```

Les classeurs sont chargés avec **pandas** (`read_excel`) ; les règles de nettoyage s'appliquent ligne par ligne pour tracer chaque correction, puis pandas produit les CSV d'import et les synthèses du rapport qualité.

Le script affiche la synthèse et produit :

| Fichier | Contenu |
|---|---|
| `01_hr.department.csv` … `08_ensiasd.note.csv` | Un CSV par modèle Odoo, avec identifiants externes |
| `rapport_qualite_migration.xlsx` | Synthèse, corrections (avant/après/règle), rejets, avertissements, mapping, ordre d'import |

Import, au choix :

* **Interface** : dans chaque menu (voir la feuille « Ordre d'import »), *⚙ > Importer des enregistrements*,
  charger le CSV dans l'ordre 01 → 08, vérifier la correspondance des colonnes, *Tester* puis *Importer*.
* **Script** : `python3 importer_odoo.py --db <base> --user admin --password <mot de passe>`

L'import est rejouable : les identifiants externes mettent à jour les enregistrements existants au lieu
de créer des doublons.

## 3. Comptes utilisateurs et rôles

| Rôle (groupe) | Accès |
|---|---|
| Étudiant | Résumés **publiés** des modules de sa filière, **ses** notes, emploi du temps, calendrier des évaluations |
| Enseignant | Ses supports : dépôt, génération et publication des résumés ; saisie des notes de **ses** modules |
| Scolarité (administration) | Tout : référentiels, étudiants, enseignants, planning, toutes les notes, paramètres |

Création des comptes : **Scolarité > Annuaire > Étudiants** (ou Enseignants), sélectionner les lignes,
bouton **Créer les comptes utilisateurs**. Définir ensuite un mot de passe via
*Paramètres > Utilisateurs > Action > Changer le mot de passe*.

### Comptes de test

Après l'import des données, ce script crée (ou remet à jour) les comptes enseignant et étudiant :

```bash
cd migration
python3 creer_comptes_test.py --db <base> --user <login admin> --password <mot de passe admin>
```

| Rôle | Identifiant | Mot de passe |
|---|---|---|
| Administrateur (notre base de démonstration) | `elmouatezrime.11@gmail.com` | `admin123` |
| Enseignant (Rachid OUHAMMOU, module M04) | `rachid.o@uiz.ac.ma` | `admin123` |
| Étudiant (Anas ABOULKACEM, filière IL) | `anas.aboulkacem@edu.uiz.ac.ma` | `admin123` |

Sur une nouvelle installation, l'administrateur est le compte choisi à la création de la base.
Ce sont des mots de passe de **test** : changez-les avant toute mise en production.

## 4. Configurer l'IA

1. Créer une clé API gratuite sur [Google AI Studio](https://aistudio.google.com/apikey).
2. **Scolarité > Configuration > Paramètres** : coller la clé, garder le modèle `gemini-3.8-flash`
   (ou `gemini-3.5-flash-lite`, plus économique), cliquer **Tester la connexion**.
   La clé peut aussi être fournie par la variable d'environnement `GEMINI_API_KEY`.

Utilisation : l'enseignant crée un cours, dépose le support (PDF, DOCX, PPTX, TXT),
clique **Générer le résumé (IA)**, relit/corrige le résumé puis **Publier aux étudiants**.
Les étudiants de la filière reçoivent une notification et consultent le résumé dans **Cours et résumés IA**.

## 5. Évaluer la qualité des résumés

1. Créer 3 cours avec les PDF de `evaluation_ia/cours_exemples/` et générer leurs résumés.
2. Dans l'onglet **Qualité du résumé** de chaque cours, remplir la grille (fidélité, couverture,
   clarté, information inventée, commentaire).
3. Lancer :
   ```bash
   python3 evaluation_ia/evaluer_resumes.py --db <base> --password <mot de passe>
   ```
4. Recopier `resultats_evaluation.csv` et le menu **Analyse > Qualité des résumés IA** dans le rapport.

## 6. Tests automatisés

```bash
./odoo-bin -d test_ensiasd -i ensiasd_scolarite --test-tags=/ensiasd_scolarite --stop-after-init
```

28 tests : calcul des notes, contraintes (barème, doublons, filière), conflits d'emploi du temps et de
surveillance, synchronisation avec le Calendrier, génération du résumé (appel Gemini simulé : passage
unique, map-reduce, PDF scanné, erreurs API), extraction DOCX/PPTX, droits d'accès étudiant / enseignant.
