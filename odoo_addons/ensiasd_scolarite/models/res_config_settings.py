from odoo import fields, models
from odoo.exceptions import UserError

from .ensiasd_ai_service import DEFAULT_MODEL
from .ensiasd_note import DEFAULT_PASSING_GRADE


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    ensiasd_gemini_api_key = fields.Char(
        string="Clé API Gemini", config_parameter='ensiasd_scolarite.gemini_api_key')
    ensiasd_gemini_model = fields.Char(
        string="Modèle Gemini", config_parameter='ensiasd_scolarite.gemini_model', default=DEFAULT_MODEL)
    ensiasd_summary_length = fields.Selection([
        ('short', "Court"), ('standard', "Standard"), ('detailed', "Détaillé"),
    ], string="Longueur du résumé", config_parameter='ensiasd_scolarite.summary_length', default='standard')
    ensiasd_summary_language = fields.Selection([
        ('fr', "Français"), ('en', "Anglais"), ('source', "Langue du support"),
    ], string="Langue du résumé", config_parameter='ensiasd_scolarite.summary_language', default='fr')
    ensiasd_passing_grade = fields.Float(
        string="Note de validation d'un module", config_parameter='ensiasd_scolarite.passing_grade',
        default=DEFAULT_PASSING_GRADE)

    def action_ensiasd_test_gemini(self):
        self.execute()
        try:
            model, answer = self.env['ensiasd.ai.service'].test_connection()
        except UserError as error:
            return self._ensiasd_notify('danger', str(error))
        return self._ensiasd_notify('success', self.env._(
            "Connexion réussie au modèle %(model)s (réponse : %(answer)s).", model=model, answer=answer))

    def _ensiasd_notify(self, kind, message):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': kind, 'message': message, 'sticky': kind == 'danger'},
        }
