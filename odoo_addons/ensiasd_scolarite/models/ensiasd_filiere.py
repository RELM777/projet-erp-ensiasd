from odoo import api, fields, models


class EnsiasdFiliere(models.Model):
    _name = 'ensiasd.filiere'
    _description = "Filière"
    _order = 'code, id'
    _rec_names_search = ['code', 'name']

    code = fields.Char(string="Code", required=True)
    name = fields.Char(string="Intitulé", required=True)
    coordinator_id = fields.Many2one(
        'hr.employee', string="Coordonnateur",
        domain="[('ensiasd_is_teacher', '=', True)]")
    module_ids = fields.Many2many(
        'ensiasd.module', 'ensiasd_module_filiere_rel', 'filiere_id', 'module_id',
        string="Modules")
    student_ids = fields.One2many('res.partner', 'ensiasd_filiere_id', string="Étudiants")
    student_count = fields.Integer(string="Nombre d'étudiants", compute='_compute_student_count')
    active = fields.Boolean(default=True)

    _code_unique = models.Constraint('UNIQUE(code)', "Ce code de filière existe déjà.")

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for filiere in self:
            filiere.display_name = f"{filiere.code} - {filiere.name}" if filiere.code else filiere.name

    @api.depends('student_ids')
    def _compute_student_count(self):
        counts = dict(self.env['res.partner']._read_group(
            [('ensiasd_filiere_id', 'in', self.ids), ('ensiasd_is_student', '=', True)],
            ['ensiasd_filiere_id'], ['__count']))
        for filiere in self:
            filiere.student_count = counts.get(filiere, 0)

    def action_view_students(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ensiasd_scolarite.res_partner_action_student')
        action['domain'] = [('ensiasd_filiere_id', '=', self.id), ('ensiasd_is_student', '=', True)]
        action['context'] = {'default_ensiasd_filiere_id': self.id, 'default_ensiasd_is_student': True}
        return action
