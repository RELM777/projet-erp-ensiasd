from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command

GRADES = [
    ('pa', "Professeur Assistant (PA)"),
    ('ph', "Professeur Habilité (PH)"),
    ('pes', "Professeur de l'Enseignement Supérieur (PES)"),
]


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    ensiasd_is_teacher = fields.Boolean(string="Enseignant ENSIASD", index=True)
    ensiasd_code = fields.Char(string="Code enseignant", copy=False)
    ensiasd_grade = fields.Selection(GRADES, string="Grade")
    ensiasd_hire_date = fields.Date(string="Date de recrutement")
    ensiasd_module_ids = fields.Many2many(
        'ensiasd.module', 'ensiasd_module_teacher_rel', 'employee_id', 'module_id',
        string="Modules enseignés")

    _ensiasd_code_unique = models.Constraint('UNIQUE(ensiasd_code)', "Ce code enseignant existe déjà.")

    def action_ensiasd_create_user(self):
        """Crée un compte utilisateur (groupe Enseignant) relié à chaque enseignant sélectionné."""
        if not self.env.user.has_group('ensiasd_scolarite.group_ensiasd_admin'):
            raise AccessError(self.env._("Seule la scolarité peut créer des comptes enseignants."))
        group = self.env.ref('ensiasd_scolarite.group_ensiasd_teacher')
        teachers = self.filtered(lambda e: e.ensiasd_is_teacher and not e.user_id)
        missing = teachers.filtered(lambda e: not e.work_email)
        if missing:
            raise UserError(self.env._(
                "Adresse e-mail professionnelle manquante pour : %(names)s",
                names=", ".join(missing.mapped('name'))))
        Users = self.env['res.users'].sudo().with_context(no_reset_password=True)
        for teacher in teachers:
            vals = {
                'name': teacher.name,
                'login': teacher.work_email,
                'group_ids': [Command.set(group.ids)],
            }
            if teacher.work_contact_id and not teacher.work_contact_id.user_ids:
                vals['partner_id'] = teacher.work_contact_id.id
            teacher.sudo().user_id = Users.create(vals)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._("%(count)s compte(s) enseignant créé(s).", count=len(teachers)),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
