{
    'name': "Scolarité ENSIASD (résumés de cours par IA)",
    'version': '20.0.1.0.0',
    'summary': "Filières, modules, emplois du temps, contrôles, examens, notes "
               "et résumé automatique des supports de cours par IA (Gemini)",
    'description': """
Gestion de la scolarité de l'ENSIASD Taroudant
==============================================
* Filières, modules, enseignants (Employés) et étudiants (Contacts)
* Emploi du temps hebdomadaire et génération de l'agenda (Calendrier)
* Contrôles et examens avec surveillants, synchronisés avec le Calendrier
* Notes de contrôle et d'examen, note finale calculée (0,4 x CC + 0,6 x EX)
* Supports de cours : l'enseignant dépose le fichier, l'IA (Google Gemini)
  génère un résumé structuré, l'enseignant le publie, l'étudiant le consulte
* Évaluation de la qualité des résumés (métriques automatiques + grille enseignant)
* Rôles : Étudiant, Enseignant, Scolarité
""",
    'author': "Trinôme ENSIASD - module ERP",
    'category': 'Education',
    'depends': ['mail', 'contacts', 'hr', 'calendar'],
    'data': [
        'security/ensiasd_scolarite_security.xml',
        'security/ir.access.csv',
        'views/ensiasd_filiere_views.xml',
        'views/ensiasd_module_views.xml',
        'views/res_partner_views.xml',
        'views/hr_employee_views.xml',
        'views/ensiasd_seance_views.xml',
        'views/ensiasd_evaluation_views.xml',
        'views/ensiasd_note_views.xml',
        'views/ensiasd_cours_views.xml',
        'wizard/ensiasd_seance_calendar_wizard_views.xml',
        'views/res_config_settings_views.xml',
        'views/ensiasd_menus.xml',
    ],
    'external_dependencies': {'python': ['requests']},
    'application': True,
    'license': 'LGPL-3',
}
