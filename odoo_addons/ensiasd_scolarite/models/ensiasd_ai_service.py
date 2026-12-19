"""Service de résumé de supports de cours par l'API Google Gemini.

Méthode (voir rapport, section 4) :
1. extraction du texte (PDF, DOCX, PPTX, TXT/MD) et nettoyage
   (en-têtes/pieds de page répétés, numéros de page, césures) ;
2. document court  -> un seul appel (« passage unique ») ;
   document long   -> map-reduce : notes de synthèse par tranche, puis synthèse finale ;
   PDF sans texte  -> le PDF est envoyé tel quel au modèle multimodal (scan) ;
3. réponse JSON structurée (résumé, points clés, notions, questions),
   transformée en HTML échappé ;
4. métriques automatiques : taux de compression, couverture des mots-clés,
   durée, jetons consommés, nombre d'appels.
"""
import base64
import io
import json
import logging
import os
import re
import time
import unicodedata
import zipfile
from collections import Counter
from xml.etree import ElementTree

import requests
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.pdf import PdfReader

_logger = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.8-flash"
CONNECT_TIMEOUT = 15      # connexion au serveur Google
REQUEST_TIMEOUT = 180     # attente de la réponse du modèle
CHUNK_CHARS = 40000          # ~10 000 jetons par tranche
MIN_TEXT_CHARS = 200         # en dessous : PDF considéré comme scanné
MAX_INLINE_PDF = 20 * 1024 * 1024
KEYWORD_COUNT = 15

LENGTHS = {
    'short': {'phrases': "3 à 4", 'points': "4 à 5", 'notions': "3 à 5", 'questions': "3"},
    'standard': {'phrases': "6 à 8", 'points': "6 à 8", 'notions': "5 à 8", 'questions': "4"},
    'detailed': {'phrases': "10 à 12", 'points': "10 à 12", 'notions': "8 à 12", 'questions': "6"},
}
LANGUAGES = {'fr': "français", 'en': "anglais", 'source': "la langue du document"}

SYSTEM_PROMPT = (
    "Tu es l'assistant pédagogique de l'ENSIASD Taroudant, une école d'ingénieurs. "
    "Tu résumes des supports de cours pour des étudiants ingénieurs.\n"
    "Règles strictes :\n"
    "- utilise UNIQUEMENT les informations présentes dans le document fourni ;\n"
    "- n'invente aucune définition, aucun chiffre, aucun exemple, aucune référence ;\n"
    "- si une partie est illisible ou absente, ne la complète pas ;\n"
    "- conserve les termes techniques exacts et les formules essentielles ;\n"
    "- style clair, phrases courtes, registre universitaire."
)

JSON_SPEC = (
    "Réponds uniquement avec un objet JSON valide, sans texte autour ni balises Markdown, de la forme :\n"
    '{"titre": "...", "resume": "...", "points_cles": ["..."], '
    '"notions": [{"terme": "...", "definition": "..."}], "questions": ["..."]}'
)

STOPWORDS = set("""
a afin ainsi alors au aucun aussi autre autres aux avant avec avoir bien c ca car ce cela celle celles celui
cependant ces cet cette ceux chaque ci comme comment d dans de des deux doit donc dont du elle elles en encore
entre est et etc ete etre eux fait faire font hors il ils j je l la le les leur leurs lors lorsque lui m ma mais
me meme memes mes moins mon n ne ni non nos notre nous on ont ou par parce pas peu peut peuvent plus pour
pourquoi qu quand que quel quelle quelles quels qui sa sans se selon ses si sinon soit son sont sous sur ta te
tels tes toi ton tous tout toute toutes tres tu un une unes uns vers via voir vos votre vous y page cours
chapitre partie exemple figure tableau definition section aussi ainsi donc alors
the and for are with that this from have has not but can will which their there been were they into its
also such these than then them may more most other some use used using when where while what each only
""".split())


def _strip_accents(text):
    return "".join(c for c in unicodedata.normalize('NFD', text) if unicodedata.category(c) != 'Mn')


def _words(text):
    return re.findall(r"[a-zA-ZÀ-ÿ][a-zA-ZÀ-ÿ'-]+", text)


class EnsiasdAiService(models.AbstractModel):
    _name = 'ensiasd.ai.service'
    _description = "Service IA de résumé de cours (Gemini)"

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    @api.model
    def _get_config(self):
        icp = self.env['ir.config_parameter'].sudo()
        api_key = icp.get_str('ensiasd_scolarite.gemini_api_key') or os.environ.get('GEMINI_API_KEY', '')
        if not api_key:
            raise UserError(self.env._(
                "Aucune clé API Gemini n'est configurée. Renseignez-la dans "
                "Scolarité > Configuration > Paramètres (ou la variable d'environnement GEMINI_API_KEY)."))
        return {
            'api_key': api_key.strip(),
            'model': (icp.get_str('ensiasd_scolarite.gemini_model') or DEFAULT_MODEL).strip(),
            'length': icp.get_str('ensiasd_scolarite.summary_length') or 'standard',
            'language': icp.get_str('ensiasd_scolarite.summary_language') or 'fr',
        }

    # ------------------------------------------------------------------
    # 1. Extraction et nettoyage du texte
    # ------------------------------------------------------------------
    @api.model
    def _extract_pages(self, content, filename):
        """Retourne la liste des « pages » de texte du document."""
        name = (filename or '').lower()
        if content[:5] == b'%PDF-' or name.endswith('.pdf'):
            try:
                reader = PdfReader(io.BytesIO(content))
                return [page.extract_text() or '' for page in reader.pages]
            except Exception as e:  # noqa: BLE001 - toute erreur de lecture PDF devient un message clair
                raise UserError(self.env._("Le PDF est illisible ou protégé : %(error)s", error=e)) from e
        if name.endswith(('.docx', '.pptx')):
            return self._extract_office_pages(content, name)
        if name.endswith(('.txt', '.md', '.csv')):
            return [content.decode('utf-8', errors='replace')]
        raise UserError(self.env._(
            "Format non pris en charge (%(name)s). Formats acceptés : PDF, DOCX, PPTX, TXT, MD.", name=filename))

    @api.model
    def _extract_office_pages(self, content, name):
        try:
            archive = zipfile.ZipFile(io.BytesIO(content))
        except zipfile.BadZipFile as e:
            raise UserError(self.env._("Fichier Office invalide.")) from e
        if name.endswith('.docx'):
            root = ElementTree.fromstring(archive.read('word/document.xml'))
            ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            paragraphs = ["".join(t.text or '' for t in p.iter(ns + 't')) for p in root.iter(ns + 'p')]
            return ["\n".join(p for p in paragraphs if p.strip())]
        slides = sorted(
            (n for n in archive.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)),
            key=lambda n: int(re.search(r'(\d+)', n.rsplit('/', 1)[1]).group(1)))
        ns = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
        pages = []
        for slide in slides:
            root = ElementTree.fromstring(archive.read(slide))
            lines = ["".join(t.text or '' for t in p.iter(ns + 't')) for p in root.iter(ns + 'p')]
            pages.append("\n".join(line for line in lines if line.strip()))
        return pages

    @api.model
    def _clean_pages(self, pages):
        """Supprime en-têtes/pieds répétés, numéros de page et césures ; retourne un texte unique."""
        split_pages = [[line.strip() for line in (p or '').splitlines()] for p in pages]
        repeated = set()
        if len(split_pages) >= 3:
            counts = Counter(line for lines in split_pages for line in set(lines) if line)
            repeated = {line for line, n in counts.items() if n >= 0.5 * len(split_pages) and len(line) < 120}
        cleaned = []
        for number, lines in enumerate(split_pages, start=1):
            kept = [line for line in lines
                    if line and line not in repeated
                    and not re.fullmatch(r"(page\s*)?\d{1,4}(\s*/\s*\d{1,4})?", line, re.IGNORECASE)]
            if kept:
                cleaned.append(f"[Page {number}]\n" + "\n".join(kept))
        text = "\n\n".join(cleaned)
        text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)   # césures en fin de ligne
        text = re.sub(r"[ \t]+", " ", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()

    @api.model
    def _split_chunks(self, text, size=None):
        """Découpe en tranches de ~size caractères sans couper les pages/paragraphes."""
        size = size or CHUNK_CHARS
        chunks, current = [], ""
        for block in re.split(r"\n\n(?=\[Page \d+\])|\n\n", text):
            if current and len(current) + len(block) + 2 > size:
                chunks.append(current)
                current = ""
            while len(block) > size:
                chunks.append(block[:size])
                block = block[size:]
            current = f"{current}\n\n{block}" if current else block
        if current:
            chunks.append(current)
        return chunks

    # ------------------------------------------------------------------
    # 2. Appel à l'API Gemini
    # ------------------------------------------------------------------
    @api.model
    def _gemini_generate(self, config, parts, json_mode=False):
        """Un appel generateContent. Retourne (texte, jetons_entrée, jetons_sortie)."""
        payload = {
            'systemInstruction': {'parts': [{'text': SYSTEM_PROMPT}]},
            'contents': [{'role': 'user', 'parts': parts}],
        }
        if json_mode:
            payload['generationConfig'] = {'responseMimeType': 'application/json'}
        url = GEMINI_URL.format(model=config['model'])
        headers = {'x-goog-api-key': config['api_key'], 'Content-Type': 'application/json'}
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=(CONNECT_TIMEOUT, REQUEST_TIMEOUT))
            if response.status_code == 400 and json_mode:
                # Certains modèles refusent responseMimeType : on retente sans
                payload.pop('generationConfig')
                response = requests.post(url, headers=headers, json=payload, timeout=(CONNECT_TIMEOUT, REQUEST_TIMEOUT))
        except (requests.exceptions.ConnectTimeout, requests.exceptions.ConnectionError) as e:
            raise UserError(self.env._(
                "Le serveur Odoo n'arrive pas à se connecter à generativelanguage.googleapis.com. "
                "Vérifiez que le pare-feu, l'antivirus ou un proxy n'empêche pas le service Odoo "
                "(python.exe) d'accéder à Internet. Détail : %(error)s", error=e)) from e
        except requests.exceptions.Timeout as e:
            raise UserError(self.env._("L'API Gemini n'a pas répondu à temps (> %(s)s s).", s=REQUEST_TIMEOUT)) from e
        except requests.exceptions.RequestException as e:
            raise UserError(self.env._("Impossible de joindre l'API Gemini : %(error)s", error=e)) from e
        if response.status_code != 200:
            raise UserError(self._format_api_error(response, config['model']))
        data = response.json()
        candidates = data.get('candidates') or []
        if not candidates:
            reason = (data.get('promptFeedback') or {}).get('blockReason', 'inconnue')
            raise UserError(self.env._("Gemini a refusé de traiter le document (raison : %(r)s).", r=reason))
        candidate = candidates[0]
        text = "".join(part.get('text', '') for part in (candidate.get('content') or {}).get('parts', [])
                       if not part.get('thought'))
        if not text.strip():
            raise UserError(self.env._(
                "Réponse vide de Gemini (motif de fin : %(r)s).", r=candidate.get('finishReason', 'inconnu')))
        usage = data.get('usageMetadata') or {}
        return text, usage.get('promptTokenCount', 0), usage.get('candidatesTokenCount', 0)

    @api.model
    def _format_api_error(self, response, model):
        try:
            detail = response.json().get('error', {}).get('message', '')
        except ValueError:
            detail = response.text
        detail = (detail or '')[:300]
        messages = {
            400: self.env._("Requête refusée par Gemini (paramètre ou document invalide)."),
            401: self.env._("Clé API Gemini invalide."),
            403: self.env._("Clé API Gemini non autorisée pour ce modèle ou ce projet."),
            404: self.env._("Modèle Gemini introuvable : %(model)s. Vérifiez son nom dans les paramètres.", model=model),
            429: self.env._("Quota de l'API Gemini dépassé : réessayez dans une minute ou changez de modèle."),
        }
        base = messages.get(response.status_code) or self.env._(
            "Service Gemini indisponible (HTTP %(code)s).", code=response.status_code)
        return f"{base} {detail}".strip()

    # ------------------------------------------------------------------
    # 3. Prompts et méthode de résumé
    # ------------------------------------------------------------------
    @api.model
    def _final_prompt(self, config, title, module, body, from_notes=False):
        length = LENGTHS.get(config['length'], LENGTHS['standard'])
        source = ("Le texte ci-dessous est constitué de notes de synthèse fidèles, rédigées partie par partie, "
                  "d'un support de cours. Fusionne-les sans redondance.\n") if from_notes else ""
        return (
            f"Support de cours : « {title} » (module : {module}).\n{source}"
            f"Produis une fiche de révision en {LANGUAGES.get(config['language'], 'français')} :\n"
            f"- \"titre\" : le titre du cours ;\n"
            f"- \"resume\" : un résumé de {length['phrases']} phrases donnant l'idée générale et la structure du cours ;\n"
            f"- \"points_cles\" : {length['points']} points essentiels, une phrase chacun ;\n"
            f"- \"notions\" : {length['notions']} notions ou définitions importantes ;\n"
            f"- \"questions\" : {length['questions']} questions de révision dont la réponse se trouve dans le cours.\n"
            f"{JSON_SPEC}\n"
            + ("--- DÉBUT DU DOCUMENT ---\n" + body + "\n--- FIN DU DOCUMENT ---" if body else "")
        )

    @api.model
    def _map_prompt(self, config, index, total, chunk):
        return (
            f"Voici la partie {index}/{total} d'un support de cours. Rédige en "
            f"{LANGUAGES.get(config['language'], 'français')} des notes de synthèse fidèles "
            "(12 puces au maximum) : idées principales, définitions, résultats et formules importants. "
            "N'ajoute rien qui ne figure pas dans le texte. Réponds en texte brut, une puce par ligne commençant par « - ».\n"
            f"--- PARTIE {index}/{total} ---\n{chunk}\n--- FIN DE LA PARTIE ---"
        )

    @api.model
    def summarize_document(self, content, filename, title, module):
        """Point d'entrée : résume un document et retourne le résultat et ses métriques."""
        config = self._get_config()
        started = time.monotonic()
        usage = {'prompt': 0, 'output': 0, 'calls': 0}

        def call(parts, json_mode=False):
            text, tokens_in, tokens_out = self._gemini_generate(config, parts, json_mode)
            usage['prompt'] += tokens_in
            usage['output'] += tokens_out
            usage['calls'] += 1
            return text

        pages = self._extract_pages(content, filename)
        text = self._clean_pages(pages)
        is_pdf = content[:5] == b'%PDF-'
        if len(text) < MIN_TEXT_CHARS and is_pdf:
            if len(content) > MAX_INLINE_PDF:
                raise UserError(self.env._("PDF scanné trop volumineux (> 20 Mo) pour être envoyé au modèle."))
            method = 'multimodal'
            raw = call([
                {'inline_data': {'mime_type': 'application/pdf', 'data': base64.b64encode(content).decode()}},
                {'text': self._final_prompt(config, title, module, "")},
            ], json_mode=True)
        elif len(text) < MIN_TEXT_CHARS:
            raise UserError(self.env._("Le document ne contient pas assez de texte à résumer."))
        elif len(text) <= CHUNK_CHARS:
            method = 'direct'
            raw = call([{'text': self._final_prompt(config, title, module, text)}], json_mode=True)
        else:
            method = 'map_reduce'
            chunks = self._split_chunks(text)
            notes = [call([{'text': self._map_prompt(config, i, len(chunks), chunk)}])
                     for i, chunk in enumerate(chunks, start=1)]
            joined = "\n\n".join(f"[Partie {i}]\n{n.strip()}" for i, n in enumerate(notes, start=1))
            raw = call([{'text': self._final_prompt(config, title, module, joined, from_notes=True)}], json_mode=True)

        data = self._parse_json(raw)
        summary_plain = self._plain_text(data)
        source_words = len(_words(text))
        summary_words = len(_words(summary_plain))
        return {
            'html': self._render_html(data, config['model']),
            'method': method,
            'model': config['model'],
            'extracted_text': text,
            'source_words': source_words,
            'summary_words': summary_words,
            'keyword_coverage': self._keyword_coverage(text, summary_plain) if text else 0.0,
            'duration': round(time.monotonic() - started, 2),
            'prompt_tokens': usage['prompt'],
            'output_tokens': usage['output'],
            'calls': usage['calls'],
        }

    # ------------------------------------------------------------------
    # 4. Mise en forme et métriques
    # ------------------------------------------------------------------
    @api.model
    def _parse_json(self, raw):
        text = raw.strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
        start, end = text.find('{'), text.rfind('}')
        try:
            data = json.loads(text[start:end + 1] if start != -1 else text)
        except ValueError as e:
            _logger.warning("Réponse Gemini non JSON : %s", raw[:500])
            raise UserError(self.env._("La réponse de l'IA n'est pas au format attendu (JSON). Relancez la génération.")) from e
        if not isinstance(data, dict) or not data.get('resume'):
            raise UserError(self.env._("La réponse de l'IA ne contient pas de résumé."))

        def as_list(value):
            if isinstance(value, list):
                return value
            return [value] if value else []

        notions = []
        for item in as_list(data.get('notions')):
            if isinstance(item, dict):
                notions.append({'terme': str(item.get('terme', '')).strip(),
                                'definition': str(item.get('definition', '')).strip()})
            elif item:
                notions.append({'terme': str(item).strip(), 'definition': ''})
        return {
            'titre': str(data.get('titre') or '').strip(),
            'resume': str(data.get('resume') or '').strip(),
            'points_cles': [str(p).strip() for p in as_list(data.get('points_cles')) if str(p).strip()],
            'notions': [n for n in notions if n['terme']],
            'questions': [str(q).strip() for q in as_list(data.get('questions')) if str(q).strip()],
        }

    @api.model
    def _plain_text(self, data):
        parts = [data['resume'], *data['points_cles'],
                 *(f"{n['terme']} {n['definition']}" for n in data['notions'])]
        return "\n".join(parts)

    @api.model
    def _render_html(self, data, model):
        html = Markup()
        html += Markup("<h3>Résumé</h3><p>%s</p>") % data['resume']
        if data['points_cles']:
            items = Markup("").join(Markup("<li>%s</li>") % p for p in data['points_cles'])
            html += Markup("<h3>Points clés</h3><ul>%s</ul>") % items
        if data['notions']:
            items = Markup("").join(
                Markup("<li><strong>%s</strong>%s</li>") % (
                    n['terme'], Markup(" : %s") % n['definition'] if n['definition'] else "")
                for n in data['notions'])
            html += Markup("<h3>Notions à retenir</h3><ul>%s</ul>") % items
        if data['questions']:
            items = Markup("").join(Markup("<li>%s</li>") % q for q in data['questions'])
            html += Markup("<h3>Questions de révision</h3><ol>%s</ol>") % items
        html += Markup('<p class="text-muted small"><em>Résumé généré automatiquement par %s le %s. '
                       "Il ne remplace pas le support de cours : en cas de doute, le support fait foi.</em></p>") % (
            model, fields.Date.context_today(self).strftime('%d/%m/%Y'))
        return html

    @api.model
    def _keywords(self, text, count=KEYWORD_COUNT):
        normalized = [_strip_accents(w.lower()).strip("'-") for w in _words(text)]
        candidates = [w for w in normalized if len(w) >= 4 and w not in STOPWORDS]
        return [w for w, _n in Counter(candidates).most_common(count)]

    @api.model
    def _keyword_coverage(self, source, summary):
        """Part (%) des mots-clés les plus fréquents du support retrouvés dans le résumé."""
        keywords = self._keywords(source)
        if not keywords:
            return 0.0
        stems = {_strip_accents(w.lower())[:6] for w in _words(summary)}
        found = sum(1 for k in keywords if k[:6] in stems)
        return round(100.0 * found / len(keywords), 1)

    @api.model
    def test_connection(self):
        config = self._get_config()
        text, _in, _out = self._gemini_generate(config, [{'text': "Réponds uniquement par le mot OK."}])
        return config['model'], text.strip()[:50]
