from odoo import api, fields, models

SEMESTERS = [('s1', "S1"), ('s2', "S2"), ('s3', "S3"), ('s4', "S4"), ('s5', "S5"), ('s6', "S6")]


class EnsiasdModule(models.Model):
    _name = 'ensiasd.module'
    _description = "Module d'enseignement"
    _order = 'code, id'
    _rec_names_search = ['code', 'name']

    code = fields.Char(string="Code", required=True)
    name = fields.Char(string="Intitulé", required=True)
    semester = fields.Selection(SEMESTERS, string="Semestre", default='s1', required=True)
    hours = fields.Integer(string="Volume horaire (h)")
    coefficient = fields.Float(string="Coefficient", default=1.0)
    responsible_id = fields.Many2one(
        'hr.employee', string="Responsable", domain="[('ensiasd_is_teacher', '=', True)]")
    teacher_ids = fields.Many2many(
        'hr.employee', 'ensiasd_module_teacher_rel', 'module_id', 'employee_id',
        string="Enseignants", domain="[('ensiasd_is_teacher', '=', True)]")
    filiere_ids = fields.Many2many(
        'ensiasd.filiere', 'ensiasd_module_filiere_rel', 'module_id', 'filiere_id',
        string="Filières")
    cours_ids = fields.One2many('ensiasd.cours', 'module_id', string="Supports de cours")
    active = fields.Boolean(default=True)

    _code_unique = models.Constraint('UNIQUE(code)', "Ce code de module existe déjà.")
    _coefficient_positive = models.Constraint('CHECK(coefficient > 0)', "Le coefficient doit être positif.")

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for module in self:
            module.display_name = f"{module.code} - {module.name}" if module.code else module.name
