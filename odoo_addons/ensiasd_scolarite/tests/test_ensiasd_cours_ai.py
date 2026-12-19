import base64
import json
from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools.binary import BinaryBytes

from .common import EnsiasdCommon, make_pdf

POST = 'odoo.addons.ensiasd_scolarite.models.ensiasd_ai_service.requests.post'
SERVICE = 'odoo.addons.ensiasd_scolarite.models.ensiasd_ai_service'

COURSE_PAGES = [
    ["Chapitre 2 : Regression lineaire",
     "La regression lineaire modelise une variable cible continue",
     "comme une combinaison lineaire de variables explicatives.",
     "Les coefficients sont estimes par la methode des moindres carres",
     "qui minimise la somme des carres des residus."],
    ["Evaluation du modele",
     "Le coefficient de determination R2 mesure la part de variance expliquee.",
     "L'erreur quadratique moyenne (MSE) mesure l'ecart moyen au carre.",
     "La validation croisee estime l'erreur de generalisation."],
    ["Regularisation",
     "La regression Ridge penalise la norme L2 des coefficients.",
     "La regression Lasso penalise la norme L1 et selectionne des variables.",
     "Le surapprentissage apparait quand le modele colle aux donnees d'entrainement."],
]

SUMMARY_JSON = {
    "titre": "Régression linéaire",
    "resume": "Le cours présente la régression linéaire, l'estimation par moindres carrés, "
              "l'évaluation du modèle et la régularisation.",
    "points_cles": ["Les coefficients sont estimés par les moindres carrés.",
                    "R2 et MSE évaluent la qualité du modèle.",
                    "Ridge (L2) et Lasso (L1) limitent le surapprentissage.",
                    "<script>alert(1)</script>"],
    "notions": [{"terme": "Validation croisée", "definition": "estime l'erreur de généralisation"}],
    "questions": ["Quelle différence entre Ridge et Lasso ?"],
}


def gemini_response(payload_text, status=200, prompt_tokens=1200, output_tokens=300):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": payload_text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": prompt_tokens, "candidatesTokenCount": output_tokens},
    }
    return response


@tagged('post_install', '-at_install', 'ensiasd')
class TestEnsiasdCoursAi(EnsiasdCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pdf = make_pdf(COURSE_PAGES)
        cls.cours = cls.env['ensiasd.cours'].with_user(cls.user_teacher).create({
            'name': "Chapitre 2 - Régression linéaire",
            'module_id': cls.module_ml.id,
            'document': BinaryBytes(cls.pdf, filename='ml_chap2.pdf'),
            'document_name': 'ml_chap2.pdf',
        })

    def test_teacher_is_default_author(self):
        self.assertEqual(self.cours.teacher_id, self.teacher)

    def test_extraction_removes_repeated_header(self):
        service = self.env['ensiasd.ai.service']
        text = service._clean_pages(service._extract_pages(self.pdf, 'ml_chap2.pdf'))
        self.assertIn("moindres carres", text)
        self.assertIn("[Page 3]", text)
        self.assertEqual(text.count("ENSIASD Taroudant - Support de cours"), 0)

    def test_generate_summary_direct(self):
        with patch(POST, return_value=gemini_response(json.dumps(SUMMARY_JSON))) as post:
            self.cours.with_user(self.user_teacher).action_generate_summary()
        self.assertEqual(post.call_count, 1)
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload['generationConfig']['responseMimeType'], 'application/json')
        self.assertIn("moindres carres", payload['contents'][0]['parts'][0]['text'])
        self.assertEqual(post.call_args.kwargs['headers']['x-goog-api-key'], 'test-key')
        cours = self.cours
        self.assertEqual(cours.summary_state, 'done')
        self.assertEqual(cours.summary_method, 'direct')
        self.assertIn("Points clés", cours.summary)
        self.assertNotIn("<script>", cours.summary)  # contenu de l'IA échappé
        self.assertEqual(cours.prompt_tokens, 1200)
        self.assertGreater(cours.source_word_count, cours.summary_word_count)
        self.assertGreater(cours.keyword_coverage, 0)
        self.assertGreater(cours.compression_ratio, 0)

    def test_generate_summary_map_reduce(self):
        def fake_post(url, headers, json, timeout):  # noqa: A002 - signature de requests.post
            if 'generationConfig' in json:  # appel final (JSON)
                return gemini_response(globals()['json'].dumps(SUMMARY_JSON))
            return gemini_response("- Notes de synthèse de la partie")

        with patch(f'{SERVICE}.CHUNK_CHARS', 250), patch(POST, side_effect=fake_post) as post:
            self.cours.with_user(self.user_teacher).action_generate_summary()
        self.assertEqual(self.cours.summary_method, 'map_reduce')
        self.assertGreaterEqual(post.call_count, 3)
        last_prompt = post.call_args.kwargs['json']['contents'][0]['parts'][0]['text']
        self.assertIn("notes de synthèse", last_prompt)
        self.assertEqual(self.cours.api_calls, post.call_count)

    def test_scanned_pdf_sent_as_multimodal(self):
        scanned = make_pdf([[], []])  # PDF sans texte, comme un scan
        cours = self.env['ensiasd.cours'].create({
            'name': "Cours scanné", 'module_id': self.module_ml.id, 'teacher_id': self.teacher.id,
            'document': BinaryBytes(scanned, filename='scan.pdf'), 'document_name': 'scan.pdf'})
        with patch(POST, return_value=gemini_response(json.dumps(SUMMARY_JSON))) as post:
            cours.action_generate_summary()
        parts = post.call_args.kwargs['json']['contents'][0]['parts']
        self.assertEqual(parts[0]['inline_data']['mime_type'], 'application/pdf')
        self.assertEqual(base64.b64decode(parts[0]['inline_data']['data']), scanned)
        self.assertEqual(cours.summary_method, 'multimodal')

    def test_docx_and_pptx_extraction(self):
        import io
        import zipfile
        service = self.env['ensiasd.ai.service']
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('word/document.xml', (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                '<w:p><w:r><w:t>Cryptographie asymétrique</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>RSA repose sur la factorisation.</w:t></w:r></w:p></w:body></w:document>'))
        pages = service._extract_pages(buffer.getvalue(), 'cours.docx')
        self.assertIn("RSA repose sur la factorisation.", pages[0])
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            for number, text in ((2, "Deuxième diapositive"), (1, "Première diapositive")):
                archive.writestr(f'ppt/slides/slide{number}.xml', (
                    '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                    f'<a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>'))
        pages = service._extract_pages(buffer.getvalue(), 'cours.pptx')
        self.assertEqual(pages, ["Première diapositive", "Deuxième diapositive"])

    def test_api_error_is_stored_not_raised(self):
        error = MagicMock(status_code=429)
        error.json.return_value = {"error": {"message": "Resource exhausted"}}
        with patch(POST, return_value=error):
            action = self.cours.with_user(self.user_teacher).action_generate_summary()
        self.assertEqual(self.cours.summary_state, 'error')
        self.assertIn("Quota", self.cours.summary_error)
        self.assertEqual(action['params']['type'], 'danger')

    def test_network_blocked_fails_fast_with_clear_message(self):
        import requests
        with patch(POST, side_effect=requests.exceptions.ConnectTimeout("connect timeout")) as post:
            self.cours.action_generate_summary()
        self.assertEqual(post.call_args.kwargs['timeout'][0], 15)
        self.assertEqual(self.cours.summary_state, 'error')
        self.assertIn("pare-feu", self.cours.summary_error)

    def test_missing_api_key(self):
        self.env['ir.config_parameter'].sudo().set_str('ensiasd_scolarite.gemini_api_key', False)
        with patch.dict('os.environ', {'GEMINI_API_KEY': ''}), patch(POST) as post:
            self.cours.action_generate_summary()
        post.assert_not_called()
        self.assertIn("clé API", self.cours.summary_error)

    def test_publish_requires_summary_and_new_document_unpublishes(self):
        with self.assertRaises(UserError):
            self.cours.action_publish()
        with patch(POST, return_value=gemini_response(json.dumps(SUMMARY_JSON))):
            self.cours.action_generate_summary()
        self.cours.with_user(self.user_teacher).action_publish()
        self.assertTrue(self.cours.is_published)
        message = self.cours.message_ids[0]
        self.assertIn(self.student_sd, message.partner_ids)
        self.assertNotIn(self.student_sec, message.partner_ids)
        self.cours.document = BinaryBytes(make_pdf([["Nouvelle version du support"] * 30]), filename='v2.pdf')
        self.assertEqual(self.cours.summary_state, 'outdated')
        self.assertFalse(self.cours.is_published)

    def test_invalid_json_answer(self):
        with patch(POST, return_value=gemini_response("Voici le résumé : bla bla")):
            self.cours.action_generate_summary()
        self.assertEqual(self.cours.summary_state, 'error')
