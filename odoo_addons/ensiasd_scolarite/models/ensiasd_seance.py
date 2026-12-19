from odoo import api, fields, models
from odoo.exceptions import ValidationError

WEEKDAYS = [('0', "Lundi"), ('1', "Mardi"), ('2', "Mercredi"), ('3', "Jeudi"), ('4', "Vendredi"), ('5', "Samedi")]
SESSION_TYPES = [('cours', "Cours"), ('td', "TD"), ('tp', "TP")]


def format_hour(value):
    hours, minutes = divmod(round(value * 60), 60)
    return f"{int(hours):02d}:{int(minutes):02d}"


class EnsiasdSeance(models.Model):
    _name = 'ensiasd.seance'
    _description = "Séance de l'emploi du temps"
    _order = 'weekday, hour_start, filiere_id, id'

    teacher_id = fields.Many2one(
        'hr.employee', string="Enseignant", required=True, index=True,
        domain="[('ensiasd_is_teacher', '=', True)]")
    module_id = fields.Many2one('ensiasd.module', string="Module", required=True, index=True)
    filiere_id = fields.Many2one('ensiasd.filiere', string="Filière", required=True, index=True)
    weekday = fields.Selection(WEEKDAYS, string="Jour", required=True)
    hour_start = fields.Float(string="Début", required=True, aggregator=None)
    hour_end = fields.Float(string="Fin", required=True, aggregator=None)
    room = fields.Char(string="Salle")
    session_type = fields.Selection(SESSION_TYPES, string="Type", required=True, default='cours')
    calendar_event_id = fields.Many2one('calendar.event', string="Événement agenda", copy=False, readonly=True)

    _hours_check = models.Constraint(
        'CHECK(hour_start >= 0 AND hour_end <= 24 AND hour_end > hour_start)',
        "L'heure de fin doit être postérieure à l'heure de début.")

    @api.depends('module_id', 'weekday', 'hour_start', 'hour_end', 'session_type')
    def _compute_display_name(self):
        days = dict(WEEKDAYS)
        types = dict(SESSION_TYPES)
        for seance in self:
            seance.display_name = (
                f"{seance.module_id.code or ''} {types.get(seance.session_type, '')} - "
                f"{days.get(seance.weekday, '')} {format_hour(seance.hour_start)}-{format_hour(seance.hour_end)}")

    @api.constrains('module_id', 'filiere_id')
    def _check_module_filiere(self):
        for seance in self:
            if seance.filiere_id not in seance.module_id.filiere_ids:
                raise ValidationError(self.env._(
                    "Le module %(module)s n'est pas enseigné dans la filière %(filiere)s.",
                    module=seance.module_id.display_name, filiere=seance.filiere_id.code))

    @api.constrains('teacher_id', 'filiere_id', 'room', 'weekday', 'hour_start', 'hour_end')
    def _check_overlaps(self):
        for seance in self:
            others = self.search([
                ('id', '!=', seance.id),
                ('weekday', '=', seance.weekday),
                ('hour_start', '<', seance.hour_end),
                ('hour_end', '>', seance.hour_start),
            ])
            for other in others:
                if other.teacher_id == seance.teacher_id:
                    reason = self.env._("l'enseignant %(name)s a déjà une séance", name=seance.teacher_id.name)
                elif seance.room and other.room == seance.room:
                    reason = self.env._("la salle %(room)s est déjà occupée", room=seance.room)
                elif other.filiere_id == seance.filiere_id:
                    reason = self.env._("la filière %(code)s a déjà une séance", code=seance.filiere_id.code)
                else:
                    continue
                raise ValidationError(self.env._(
                    "Conflit d'emploi du temps : %(reason)s à ce créneau (%(other)s).",
                    reason=reason, other=other.display_name))

    def action_open_calendar_wizard(self):
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Générer l'agenda"),
            'res_model': 'ensiasd.seance.calendar.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_seance_ids': self.ids or self.search([]).ids},
        }
