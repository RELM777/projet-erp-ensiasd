from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

_STAFF = 'ensiasd_scolarite.group_ensiasd_teacher,ensiasd_scolarite.group_ensiasd_admin'
SCORES = [('1', "1 - Très insuffisant"), ('2', "2 - Insuffisant"), ('3', "3 - Correct"),
          ('4', "4 - Bon"), ('5', "5 - Excellent")]


class EnsiasdCours(models.Model):
    _name = 'ensiasd.cours'
    _description = "Support de cours et résumé IA"
    _inherit = ['mail.thread']
    _order = 'is_published desc, write_date desc, id desc'

    name = fields.Char(string="Titre du cours", required=True, tracking=True)
    module_id = fields.Many2one('ensiasd.module', string="Module", required=True, index=True, tracking=True)
    filiere_ids = fields.Many2many(related='module_id.filiere_ids', string="Filières")
    teacher_id = fields.Many2one(
        'hr.employee', string="Enseignant", index=True, tracking=True,
        default=lambda self: self.env.user.employee_id,
        domain="[('ensiasd_is_teacher', '=', True)]")
    description = fields.Text(string="Description")
    document = fields.Binary(string="Support de cours", attachment=True)
    document_name = fields.Char(string="Nom du fichier")

    # Résumé IA
    summary = fields.Html(string="Résumé IA", sanitize=True)
    summary_state = fields.Selection([
        ('none', "À générer"),
        ('done', "Généré"),
        ('outdated', "À régénérer"),
        ('error', "Erreur"),
    ], string="État du résumé", default='none', required=True, tracking=True)
    summary_error = fields.Text(string="Erreur", readonly=True)
    summary_date = fields.Datetime(string="Généré le", readonly=True)
    summary_model = fields.Char(string="Modèle IA", readonly=True)
    summary_method = fields.Selection([
        ('direct', "Passage unique"),
        ('map_reduce', "Map-reduce (document long)"),
        ('multimodal', "PDF multimodal (document scanné)"),
    ], string="Méthode", readonly=True)
    is_published = fields.Boolean(string="Publié aux étudiants", tracking=True, copy=False)
    published_date = fields.Datetime(string="Publié le", readonly=True, copy=False)

    # Métriques automatiques (enseignants / scolarité)
    extracted_text = fields.Text(string="Texte extrait", readonly=True, groups=_STAFF)
    source_word_count = fields.Integer(string="Mots du support", readonly=True, groups=_STAFF)
    summary_word_count = fields.Integer(string="Mots du résumé", readonly=True, groups=_STAFF)
    compression_ratio = fields.Float(
        string="Taux de compression (%)", compute='_compute_compression_ratio', store=True, digits=(5, 1),
        aggregator='avg', groups=_STAFF)
    keyword_coverage = fields.Float(
        string="Couverture des mots-clés (%)", readonly=True, digits=(5, 1), aggregator='avg', groups=_STAFF,
        help="Part des 15 mots les plus fréquents du support (hors mots vides) présents dans le résumé.")
    generation_time = fields.Float(string="Durée (s)", readonly=True, digits=(6, 1), aggregator='avg', groups=_STAFF)
    prompt_tokens = fields.Integer(string="Jetons en entrée", readonly=True, groups=_STAFF)
    output_tokens = fields.Integer(string="Jetons en sortie", readonly=True, groups=_STAFF)
    api_calls = fields.Integer(string="Appels API", readonly=True, groups=_STAFF)

    # Évaluation qualitative par l'enseignant
    eval_fidelity = fields.Selection(SCORES, string="Fidélité au support", groups=_STAFF)
    eval_coverage = fields.Selection(SCORES, string="Couverture des notions", groups=_STAFF)
    eval_clarity = fields.Selection(SCORES, string="Clarté", groups=_STAFF)
    eval_hallucination = fields.Boolean(
        string="Contient une information inventée", groups=_STAFF,
        help="Cocher si le résumé affirme quelque chose qui n'est pas dans le support.")
    eval_comment = fields.Text(string="Commentaire d'évaluation", groups=_STAFF)
    eval_score = fields.Float(
        string="Note qualité (/5)", compute='_compute_eval_score', store=True, digits=(3, 2),
        aggregator='avg', groups=_STAFF)

    @api.depends('source_word_count', 'summary_word_count')
    def _compute_compression_ratio(self):
        for cours in self:
            cours.compression_ratio = (
                100.0 * cours.summary_word_count / cours.source_word_count if cours.source_word_count else 0.0)

    @api.depends('eval_fidelity', 'eval_coverage', 'eval_clarity')
    def _compute_eval_score(self):
        for cours in self:
            scores = [int(s) for s in (cours.eval_fidelity, cours.eval_coverage, cours.eval_clarity) if s]
            cours.eval_score = sum(scores) / len(scores) if scores else 0.0

    def write(self, vals):
        res = super().write(vals)
        if 'document' in vals:
            # Le support a changé : le résumé ne correspond plus, on le retire des étudiants
            self.filtered(lambda c: c.summary_state in ('done', 'error')).write({
                'summary_state': 'outdated',
                'is_published': False,
            })
        return res

    def action_generate_summary(self):
        service = self.env['ensiasd.ai.service']
        failures = []
        for cours in self:
            if not cours.document:
                raise UserError(self.env._("Déposez d'abord le support du cours « %(name)s ».", name=cours.name))
            cours.check_access('write')
            try:
                result = service.summarize_document(
                    cours.document.content, cours.document_name or cours.document.filename,
                    cours.name, cours.module_id.display_name)
            except UserError as error:
                failures.append(cours.name)
                cours.write({'summary_state': 'error', 'summary_error': str(error)})
                cours.message_post(body=self.env._("Échec de la génération du résumé : %(error)s", error=str(error)))
                continue
            cours.write({
                'summary': result['html'],
                'summary_state': 'done',
                'summary_error': False,
                'summary_date': fields.Datetime.now(),
                'summary_model': result['model'],
                'summary_method': result['method'],
                'extracted_text': result['extracted_text'],
                'source_word_count': result['source_words'],
                'summary_word_count': result['summary_words'],
                'keyword_coverage': result['keyword_coverage'],
                'generation_time': result['duration'],
                'prompt_tokens': result['prompt_tokens'],
                'output_tokens': result['output_tokens'],
                'api_calls': result['calls'],
            })
            cours.message_post(body=Markup(
                "Résumé généré par <b>%s</b> (%s) en %s s : %s mots pour %s mots de support.") % (
                result['model'], dict(self._fields['summary_method'].selection)[result['method']],
                result['duration'], result['summary_words'], result['source_words']))
        if failures:
            return self._notify('danger', self.env._(
                "Échec de la génération pour : %(names)s. Voir le message dans la fiche.", names=", ".join(failures)))
        return self._notify('success', self.env._("Résumé généré. Relisez-le puis publiez-le aux étudiants."))

    def action_publish(self):
        not_ready = self.filtered(lambda c: c.summary_state != 'done')
        if not_ready:
            raise UserError(self.env._(
                "Générez (ou régénérez) le résumé avant de publier : %(names)s",
                names=", ".join(not_ready.mapped('name'))))
        self.write({'is_published': True, 'published_date': fields.Datetime.now()})
        for cours in self:
            students = self.env['res.partner'].sudo().search([
                ('ensiasd_is_student', '=', True),
                ('ensiasd_filiere_id', 'in', cours.filiere_ids.ids),
                ('user_ids', '!=', False),
            ])
            cours.message_post(
                body=self.env._("Nouveau résumé disponible pour le cours « %(name)s ».", name=cours.name),
                partner_ids=students.ids,
                subtype_xmlid='mail.mt_note',
            )
        return self._notify('success', self.env._("Résumé publié aux étudiants des filières concernées."))

    def action_unpublish(self):
        self.write({'is_published': False})

    def _notify(self, kind, message):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': kind, 'message': message, 'sticky': kind == 'danger',
                       'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}},
        }
