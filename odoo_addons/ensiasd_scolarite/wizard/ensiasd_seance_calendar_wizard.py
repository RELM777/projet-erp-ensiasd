from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from ..models.ensiasd_seance import SESSION_TYPES

WEEKDAY_FIELDS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
DEFAULT_TZ = 'Africa/Casablanca'


class EnsiasdSeanceCalendarWizard(models.TransientModel):
    _name = 'ensiasd.seance.calendar.wizard'
    _description = "Génération de l'agenda à partir de l'emploi du temps"

    seance_ids = fields.Many2many('ensiasd.seance', string="Séances")
    date_start = fields.Date(string="Début du semestre", required=True, default=lambda self: self._default_start())
    date_end = fields.Date(string="Fin du semestre", required=True,
                           default=lambda self: self._default_start() + timedelta(weeks=14))
    invite_students = fields.Boolean(
        string="Inviter les étudiants de la filière",
        help="Ajoute les étudiants ayant un compte utilisateur comme participants.")

    @api.model
    def _default_start(self):
        today = fields.Date.context_today(self)
        return today - timedelta(days=today.weekday())

    def action_generate(self):
        self.ensure_one()
        if self.date_end <= self.date_start:
            raise UserError(self.env._("La fin du semestre doit être postérieure à son début."))
        tz = ZoneInfo(self.env.user.tz or DEFAULT_TZ)
        types = dict(SESSION_TYPES)
        Event = self.env['calendar.event'].sudo().with_context(no_mail_to_attendees=True)
        for seance in self.seance_ids:
            first_day = self.date_start + timedelta(days=(int(seance.weekday) - self.date_start.weekday()) % 7)
            start = self._to_utc(first_day, seance.hour_start, tz)
            stop = self._to_utc(first_day, seance.hour_end, tz)
            partners = seance.teacher_id.work_contact_id
            if self.invite_students:
                partners |= self.env['res.partner'].search([
                    ('ensiasd_filiere_id', '=', seance.filiere_id.id),
                    ('ensiasd_is_student', '=', True),
                    ('user_ids', '!=', False),
                ])
            vals = {
                'name': f"{seance.module_id.code} {types[seance.session_type]} - {seance.filiere_id.code}",
                'start': start,
                'stop': stop,
                'location': seance.room or False,
                'partner_ids': [Command.set(partners.ids)],
                'recurrency': True,
                'rrule_type': 'weekly',
                'interval': 1,
                'end_type': 'end_date',
                'until': self.date_end,
                WEEKDAY_FIELDS[int(seance.weekday)]: True,
            }
            if seance.calendar_event_id:
                seance.calendar_event_id.sudo().with_context(no_mail_to_attendees=True).unlink()
            seance.calendar_event_id = Event.create(vals)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._("%(count)s séance(s) ajoutée(s) à l'agenda.", count=len(self.seance_ids)),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    @staticmethod
    def _to_utc(day: date, hour: float, tz: ZoneInfo) -> datetime:
        hours, minutes = divmod(round(hour * 60), 60)
        local = datetime.combine(day, time(int(hours), int(minutes)), tzinfo=tz)
        return local.astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
