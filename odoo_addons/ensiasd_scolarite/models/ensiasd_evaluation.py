from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Command

EVALUATION_TYPES = [('controle', "Contrôle continu"), ('examen', "Examen final")]


class EnsiasdEvaluation(models.Model):
    _name = 'ensiasd.evaluation'
    _description = "Contrôle ou examen"
    _inherit = ['mail.thread']
    _order = 'date_start, name, id'

    name = fields.Char(string="Référence", required=True, copy=False)
    evaluation_type = fields.Selection(EVALUATION_TYPES, string="Type", required=True, default='controle', tracking=True)
    filiere_id = fields.Many2one('ensiasd.filiere', string="Filière", required=True, index=True)
    module_id = fields.Many2one('ensiasd.module', string="Module", required=True, index=True)
    date_start = fields.Datetime(string="Début", required=True, tracking=True)
    duration = fields.Integer(string="Durée (min)", required=True, default=90, aggregator=None)
    date_end = fields.Datetime(string="Fin", compute='_compute_date_end', store=True)
    room = fields.Char(string="Salle", tracking=True)
    supervisor_ids = fields.Many2many(
        'hr.employee', 'ensiasd_evaluation_supervisor_rel', 'evaluation_id', 'employee_id',
        string="Surveillants", domain="[('ensiasd_is_teacher', '=', True)]")
    calendar_event_id = fields.Many2one('calendar.event', string="Événement agenda", copy=False, readonly=True)

    _name_unique = models.Constraint('UNIQUE(name)', "Cette référence d'évaluation existe déjà.")
    _duration_positive = models.Constraint('CHECK(duration > 0)', "La durée doit être positive.")

    @api.depends('date_start', 'duration')
    def _compute_date_end(self):
        for evaluation in self:
            evaluation.date_end = (
                evaluation.date_start + timedelta(minutes=evaluation.duration) if evaluation.date_start else False)

    @api.constrains('module_id', 'filiere_id')
    def _check_module_filiere(self):
        for evaluation in self:
            if evaluation.filiere_id not in evaluation.module_id.filiere_ids:
                raise ValidationError(self.env._(
                    "Le module %(module)s n'est pas enseigné dans la filière %(filiere)s.",
                    module=evaluation.module_id.display_name, filiere=evaluation.filiere_id.code))

    @api.constrains('date_start', 'duration', 'filiere_id', 'room', 'supervisor_ids')
    def _check_overlaps(self):
        for evaluation in self:
            others = self.search([
                ('id', '!=', evaluation.id),
                ('date_start', '<', evaluation.date_end),
                ('date_end', '>', evaluation.date_start),
            ])
            for other in others:
                if other.filiere_id == evaluation.filiere_id:
                    reason = self.env._("la filière %(code)s passe déjà %(ref)s",
                                        code=evaluation.filiere_id.code, ref=other.name)
                elif evaluation.room and other.room == evaluation.room:
                    reason = self.env._("la salle %(room)s est déjà utilisée par %(ref)s",
                                        room=evaluation.room, ref=other.name)
                elif common := evaluation.supervisor_ids & other.supervisor_ids:
                    reason = self.env._("%(names)s surveille(nt) déjà %(ref)s",
                                        names=", ".join(common.mapped('name')), ref=other.name)
                else:
                    continue
                raise ValidationError(self.env._("Conflit de planning : %(reason)s.", reason=reason))

    @api.model_create_multi
    def create(self, vals_list):
        evaluations = super().create(vals_list)
        evaluations._sync_calendar_event()
        return evaluations

    def write(self, vals):
        res = super().write(vals)
        if {'name', 'evaluation_type', 'module_id', 'filiere_id', 'date_start',
                'duration', 'room', 'supervisor_ids'} & vals.keys():
            self._sync_calendar_event()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_calendar_event(self):
        self.calendar_event_id.sudo().unlink()

    def _sync_calendar_event(self):
        """Crée ou met à jour l'événement du module Calendrier (surveillants invités)."""
        types = dict(EVALUATION_TYPES)
        Event = self.env['calendar.event'].sudo().with_context(no_mail_to_attendees=True)
        for evaluation in self:
            partners = evaluation.supervisor_ids.work_contact_id
            vals = {
                'name': f"[{types[evaluation.evaluation_type]}] {evaluation.module_id.display_name} "
                        f"({evaluation.filiere_id.code})",
                'start': evaluation.date_start,
                'stop': evaluation.date_end,
                'location': evaluation.room or False,
                'partner_ids': [Command.set(partners.ids)],
                'description': Markup("<p>Référence : %s<br/>Surveillants : %s</p>") % (
                    evaluation.name, ", ".join(evaluation.supervisor_ids.mapped('name')) or "-"),
            }
            if evaluation.calendar_event_id:
                evaluation.calendar_event_id.sudo().write(vals)
            else:
                evaluation.calendar_event_id = Event.create(vals)

    def action_open_calendar_event(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'calendar.event',
            'res_id': self.calendar_event_id.id,
            'view_mode': 'form',
        }
