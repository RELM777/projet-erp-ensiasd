import re

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command


_ADMIN = 'ensiasd_scolarite.group_ensiasd_admin'
_STAFF = 'ensiasd_scolarite.group_ensiasd_teacher,ensiasd_scolarite.group_ensiasd_admin'


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ensiasd_is_student = fields.Boolean(string="Est un étudiant", index=True)
    ensiasd_cne = fields.Char(string="CNE", index='btree_not_null', copy=False)
    ensiasd_cin = fields.Char(string="CIN", copy=False, groups=_ADMIN)
    ensiasd_gender = fields.Selection([('m', "Masculin"), ('f', "Féminin")], string="Sexe")
    ensiasd_birthdate = fields.Date(string="Date de naissance", groups=_ADMIN)
    ensiasd_filiere_id = fields.Many2one('ensiasd.filiere', string="Filière", index='btree_not_null')
    ensiasd_enrollment_date = fields.Date(string="Date d'inscription")
    ensiasd_note_ids = fields.One2many('ensiasd.note', 'student_id', string="Notes des modules")
    ensiasd_average = fields.Float(
        string="Moyenne générale", compute='_compute_ensiasd_average', digits=(4, 2),
        compute_sudo=True, groups=_STAFF,
        help="Moyenne des notes finales disponibles, pondérée par les coefficients des modules.")

    _ensiasd_cne_unique = models.Constraint('UNIQUE(ensiasd_cne)', "Ce CNE est déjà attribué à un autre étudiant.")

    @api.constrains('ensiasd_cne', 'ensiasd_is_student')
    def _check_ensiasd_cne(self):
        for partner in self.filtered('ensiasd_is_student'):
            if not partner.ensiasd_cne or not re.fullmatch(r"[A-Z]\d{9}", partner.ensiasd_cne):
                raise ValidationError(self.env._(
                    "Le CNE de %(name)s doit contenir une lettre majuscule suivie de 9 chiffres.",
                    name=partner.name))

    @api.depends('ensiasd_note_ids.grade_final', 'ensiasd_note_ids.result')
    def _compute_ensiasd_average(self):
        for partner in self:
            notes = partner.ensiasd_note_ids.filtered(lambda n: n.result != 'pending')
            total_coef = sum(notes.mapped('coefficient'))
            partner.ensiasd_average = (
                sum(n.grade_final * n.coefficient for n in notes) / total_coef if total_coef else 0.0)

    def action_ensiasd_create_user(self):
        """Crée un compte utilisateur (groupe Étudiant) pour chaque étudiant sélectionné."""
        if not self.env.user.has_group('ensiasd_scolarite.group_ensiasd_admin'):
            raise AccessError(self.env._("Seule la scolarité peut créer des comptes étudiants."))
        group = self.env.ref('ensiasd_scolarite.group_ensiasd_student')
        students = self.filtered(lambda p: p.ensiasd_is_student and not p.user_ids)
        missing = students.filtered(lambda p: not p.email)
        if missing:
            raise UserError(self.env._(
                "Adresse e-mail manquante pour : %(names)s", names=", ".join(missing.mapped('name'))))
        self.env['res.users'].sudo().with_context(no_reset_password=True).create([{
            'name': student.name,
            'login': student.email,
            'partner_id': student.id,
            'group_ids': [Command.set(group.ids)],
        } for student in students])
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._("%(count)s compte(s) étudiant créé(s).", count=len(students)),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
