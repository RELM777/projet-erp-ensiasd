from odoo import api, fields, models
from odoo.exceptions import ValidationError

GRADE_STATES = [('graded', "Saisie"), ('absent', "Absent"), ('pending', "Non saisie")]
RESULTS = [('validated', "Validé"), ('retake', "Rattrapage"), ('pending', "Incomplet")]

CC_WEIGHT = 0.4
EXAM_WEIGHT = 0.6
DEFAULT_PASSING_GRADE = 12.0


class EnsiasdNote(models.Model):
    _name = 'ensiasd.note'
    _description = "Note d'un étudiant dans un module"
    _order = 'student_id, module_id, id'

    student_id = fields.Many2one(
        'res.partner', string="Étudiant", required=True, index=True, ondelete='cascade',
        domain="[('ensiasd_is_student', '=', True)]")
    student_cne = fields.Char(related='student_id.ensiasd_cne', string="CNE")
    filiere_id = fields.Many2one(related='student_id.ensiasd_filiere_id', store=True, string="Filière")
    module_id = fields.Many2one('ensiasd.module', string="Module", required=True, index=True)
    coefficient = fields.Float(related='module_id.coefficient', string="Coef.")
    grade_cc = fields.Float(string="Note contrôle", digits=(4, 2), aggregator='avg')
    cc_state = fields.Selection(
        GRADE_STATES, string="État contrôle", compute='_compute_cc_state', store=True,
        readonly=False, required=True, precompute=True)
    grade_exam = fields.Float(string="Note examen", digits=(4, 2), aggregator='avg')
    exam_state = fields.Selection(
        GRADE_STATES, string="État examen", compute='_compute_exam_state', store=True,
        readonly=False, required=True, precompute=True)
    grade_final = fields.Float(
        string="Note finale", compute='_compute_grade_final', store=True, digits=(4, 2), aggregator='avg',
        help="0,4 x contrôle + 0,6 x examen ; une absence compte 0.")
    result = fields.Selection(RESULTS, string="Résultat", compute='_compute_grade_final', store=True)

    _student_module_unique = models.Constraint(
        'UNIQUE(student_id, module_id)', "Cet étudiant a déjà une note pour ce module.")
    _grade_cc_range = models.Constraint(
        'CHECK(grade_cc IS NULL OR (grade_cc >= 0 AND grade_cc <= 20))', "La note de contrôle doit être entre 0 et 20.")
    _grade_exam_range = models.Constraint(
        'CHECK(grade_exam IS NULL OR (grade_exam >= 0 AND grade_exam <= 20))', "La note d'examen doit être entre 0 et 20.")

    @api.depends('grade_cc')
    def _compute_cc_state(self):
        for note in self:
            note.cc_state = self._grade_state(note.cc_state, note.grade_cc)

    @api.depends('grade_exam')
    def _compute_exam_state(self):
        for note in self:
            note.exam_state = self._grade_state(note.exam_state, note.grade_exam)

    @api.model
    def _grade_state(self, state, grade):
        """Une note saisie passe l'état à « Saisie » ; une absence déclarée est conservée."""
        if state == 'absent':
            return state
        return 'graded' if grade else (state or 'pending')

    @api.depends('grade_cc', 'grade_exam', 'cc_state', 'exam_state')
    def _compute_grade_final(self):
        passing = self.env['ir.config_parameter'].sudo().get_float(
            'ensiasd_scolarite.passing_grade', DEFAULT_PASSING_GRADE)
        for note in self:
            if 'pending' in (note.cc_state, note.exam_state):
                note.grade_final = 0.0
                note.result = 'pending'
                continue
            cc = note.grade_cc if note.cc_state == 'graded' else 0.0
            exam = note.grade_exam if note.exam_state == 'graded' else 0.0
            note.grade_final = round(CC_WEIGHT * cc + EXAM_WEIGHT * exam, 2)
            note.result = 'validated' if note.grade_final >= passing else 'retake'

    @api.depends('student_id', 'module_id')
    def _compute_display_name(self):
        for note in self:
            note.display_name = f"{note.student_id.name or ''} - {note.module_id.code or ''}"

    @api.constrains('student_id', 'module_id')
    def _check_module_in_filiere(self):
        for note in self:
            filiere = note.student_id.ensiasd_filiere_id
            if filiere and filiere not in note.module_id.filiere_ids:
                raise ValidationError(self.env._(
                    "Le module %(module)s ne fait pas partie de la filière %(filiere)s de %(student)s.",
                    module=note.module_id.code, filiere=filiere.code, student=note.student_id.name))

    @api.onchange('cc_state')
    def _onchange_cc_state(self):
        if self.cc_state != 'graded':
            self.grade_cc = 0.0

    @api.onchange('exam_state')
    def _onchange_exam_state(self):
        if self.exam_state != 'graded':
            self.grade_exam = 0.0
