"""
«Un poco de español» — Daily Spanish mini-newspaper for 80mm ESC/POS thermal printers.

Content generation via LiteLLM, rendering via PIL, printing via ESC/POS.
Designed as an extension to the existing escposprinter Flask service.
"""

import json
import os
import re
import math
import random
import logging
from datetime import date, datetime
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont
from escpos.printer import Network, Dummy

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PRINTER_IP = '192.168.2.134'
# Use LiteLLM (OpenAI-compatible) — available even when Dynac is down
LLM_API_URL = os.environ.get('LITELLM_API_URL', 'http://192.168.2.41:4100/v1/chat/completions')
LLM_API_KEY = os.environ.get('LITELLM_API_KEY', 'sk-h09KJEA3N0EgZVvQrHQdFw')
# 'fast' = local Dynac Qwen with cloud fallback; always available
LLM_MODEL = os.environ.get('LEARN_SPANISH_MODEL', 'fast')

# Printer specs: 80mm ESC/POS at 203dpi → 576 pixels wide
PRINT_WIDTH = 576
PRINT_MARGIN = 16  # pixels of side margin
USABLE_WIDTH = PRINT_WIDTH - 2 * PRINT_MARGIN  # 544 px

# Paths
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / 'data'
ARCHIVE_DIR = DATA_DIR / 'spanish_newspaper'
ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

# Fonts — DejaVu supports Spanish/German special characters
FONT_SERIF = '/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf'
FONT_SERIF_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'
FONT_SERIF_ITALIC = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf'
FONT_SANS = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
FONT_SANS_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
FONT_SANS_CONDENSED = '/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf'
FONT_SANS_CONDENSED_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf'
FONT_MONO = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'

# Logging
logger = logging.getLogger('learn_spanish')

# ---------------------------------------------------------------------------
# Topic management
# ---------------------------------------------------------------------------

TOPIC_POOL = [
    "La historia de la Alhambra de Granada",
    "El camino de Santiago: una ruta milenaria",
    "Flamenco: más que música, una forma de vivir",
    "Los castillos medievales de España",
    "El aceite de oliva: oro líquido andaluz",
    "La gastronomía vasca: pintxos y tradición",
    "Gaudí y la Sagrada Familia de Barcelona",
    "Los parques nacionales de España",
    "La fiesta de San Fermín en Pamplona",
    "El Museo del Prado: tesoros de Madrid",
    "La costa brava: del mar a los pueblos",
    "Las Islas Canarias: volcanes y playas",
    "La Semana Santa en Sevilla",
    "El Quijote: la obra cumbre de Cervantes",
    "El parque de Doñana: un paraíso natural",
    "La Rioja: el vino y sus bodegas",
    "Toledo: tres culturas en una ciudad",
    "El metro de Madrid: historia bajo tierra",
    "Federico García Lorca: el poeta de Granada",
    "La tortilla española: un plato nacional",
    "El sistema solar: nuestro vecindario cósmico",
    "Los planetas y sus lunas",
    "El cambio climático en el Mediterráneo",
    "La energía renovable en España",
    "Los bosques y los incendios de verano",
    "El agua: un recurso escaso",
    "La contaminación de los océanos",
    "Los animales en peligro de extinción",
    "Los volcanes: fuego bajo la tierra",
    "La electricidad que usamos cada día",
    "El internet: cómo funciona la red",
    "Los idiomas del mundo",
    "La música clásica y sus grandes compositores",
    "El cine español: de Almodóvar a hoy",
    "Las bibliotecas: tesoros de conocimiento",
    "Los relojes: cómo medimos el tiempo",
    "La cocina mediterránea: salud y sabor",
    "Un día en un mercado español",
    "Las estaciones del año y sus frutas",
    "Los pájaros de España",
    "El mar y sus criaturas",
    "Las montañas más altas de España",
    "Un viaje en tren por España",
    "La historia de los romanos en Hispania",
    "Los árabes en al-Ándalus",
    "El descubrimiento de América",
    "La guerra civil española",
    "Los reyes de España",
    "La fruta de temporada en España",
    "El pan: tradición y recetas",
    "El café: de la semilla a la taza",
    "Una historia de los juguetes",
    "Los inventos que cambiaron el mundo",
    "Las plantas medicinales",
    "Un jardín en primavera",
    "Los deportes populares en España",
    "El fútbol: pasión nacional",
    "Los Juegos Olímpicos",
    "Los puentes famosos de España",
    "Los ríos de España",
    "Una noche de estrellas: astronomía básica",
    "La luna: nuestra vecina del cielo",
    "El fuego: amigo y enemigo",
    "Los colores y sus significados",
    "Un día en la playa",
    "Los caballos: compañeros del ser humano",
    "Los perros: nuestros mejores amigos",
    "Las flores del campo en primavera",
    "El sabor del chocolate: de América a Europa",
    "La sal: un mineral esencial",
    "Una receta de paella valenciana",
    "El gazpacho andaluz: sopa fría de verano",
    "Los postres españoles tradicionales",
    "El horario español: comidas y cenas",
    "La siesta: mito y realidad",
    "El transporte público en España",
    "Las casas con patio andaluz",
    "Una ciudad inteligente del futuro",
    "Los robots y la vida cotidiana",
    "La inteligencia artificial: qué es y qué hace",
]


def get_next_edition_number():
    """Get the next sequential edition number from the archive."""
    counter_file = DATA_DIR / 'spanish_newspaper_counter.json'
    if counter_file.exists():
        try:
            with open(counter_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data.get('next_edition', 1)
        except Exception:
            pass
    return 1


def increment_edition_number():
    """Increment the edition counter after a successful print."""
    counter_file = DATA_DIR / 'spanish_newspaper_counter.json'
    n = get_next_edition_number()
    with open(counter_file, 'w', encoding='utf-8') as f:
        json.dump({'next_edition': n + 1}, f)
    return n


def get_recent_topics(n=14):
    """Get the last n topics to avoid repetition."""
    topics_file = ARCHIVE_DIR / 'topics_history.json'
    if topics_file.exists():
        try:
            with open(topics_file, 'r', encoding='utf-8') as f:
                history = json.load(f)
                return [h.get('topic', '') for h in history[-n:]]
        except Exception:
            pass
    return []


def add_to_history(topic, edition_num):
    """Add a topic to the history file."""
    topics_file = ARCHIVE_DIR / 'topics_history.json'
    history = []
    if topics_file.exists():
        try:
            with open(topics_file, 'r', encoding='utf-8') as f:
                history = json.load(f)
        except Exception:
            history = []
    history.append({'topic': topic, 'edition': edition_num, 'date': str(date.today())})
    history = history[-365:]
    with open(topics_file, 'w', encoding='utf-8') as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def pick_topic():
    """Pick a topic avoiding recent repetition."""
    recent = set(get_recent_topics(14))
    available = [t for t in TOPIC_POOL if t not in recent]
    if not available:
        available = TOPIC_POOL
    return random.choice(available)


def get_past_vocabulary():
    """Get vocabulary from past editions for spaced repetition."""
    vocab_file = ARCHIVE_DIR / 'vocabulary_history.json'
    if vocab_file.exists():
        try:
            with open(vocab_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return []


def add_to_vocabulary(words):
    """Add vocabulary words to the history for spaced repetition."""
    vocab_file = ARCHIVE_DIR / 'vocabulary_history.json'
    history = get_past_vocabulary()
    history.extend(words)
    history = history[-200:]
    with open(vocab_file, 'w', encoding='utf-8') as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Content generation via LLM
# ---------------------------------------------------------------------------

CONTENT_PROMPT_TEMPLATE = """Eres el editor de un mini-periódico diario en español llamado «Un poco de español», destinado a estudiantes de español de nivel A2/B1. El periódico se imprime en una impresora térmica de 80 mm.

Hoy debes crear la edición número {edition_num} sobre el tema: «{topic}».

Genera el contenido en formato JSON con esta estructura exacta:

{{
    "topic": "{topic}",
    "level": "A2/B1",
    "lectura_title": "un título interesante para el texto",
    "lectura_text": "Un texto en español europeo de 120 a 160 palabras sobre el tema. Usa un lenguaje natural, no de libro de texto. Marca con **asteriscos** las palabras que aparecerán en la sección de vocabulario. Incluye exactamente entre 8 y 12 palabras marcadas. El texto debe ser interesante y atractivo.",
    "vocabulario": [
        {{"word": "palabra", "translation": "Übersetzung auf Deutsch"}}
    ],
    "translation_title": "Deutscher Titel",
    "translation_text": "La traducción completa y natural al alemán del texto de lectura. Sin resumir ni omitir nada.",
    "reto_main_question": "Una pregunta principal en español sobre el tema, para hablar durante dos minutos",
    "reto_supporting_questions": [
        "Pregunta de apoyo 1 en español",
        "Pregunta de apoyo 2 en español",
        "Pregunta de apoyo 3 en español"
    ],
    "reto_expressions": [
        "Expresión o inicio de frase útil 1 en español",
        "Expresión o inicio de frase útil 2 en español",
        "Expresión o inicio de frase útil 3 en español",
        "Expresión o inicio de frase útil 4 en español"
    ]
}}

Reglas importantes:
1. El texto de lectura debe estar en español europeo (de España)
2. Las traducciones al alemán deben ser naturales y precisas
3. Las palabras de vocabulario deben aparecer realmente en el texto de lectura
4. Para los sustantivos, incluye el artículo (der/die/das) en la traducción alemana
5. Para los verbos, usa el infinitivo en la traducción
6. El nivel debe ser A2/B1 — no demasiado simple, no demasiado complejo
7. Varía el estilo: algunos días narrativo, otros descriptivo, otros conversacional
8. No uses lenguaje de libro de texto; escribe como hablaría un español real
9. IMPORTANTE: Incluye exactamente entre 8 y 12 palabras de vocabulario

Aquí hay algo de vocabulario de ediciones anteriores que podrías reutilizar de forma natural: {past_vocab}

Responde SOLO con el JSON, sin texto adicional antes ni después."""


def generate_content(topic=None, edition_num=None):
    """Generate one edition's content via LLM API."""
    if topic is None:
        topic = pick_topic()
    if edition_num is None:
        edition_num = get_next_edition_number()

    past_vocab_raw = get_past_vocabulary()
    past_vocab = ', '.join(past_vocab_raw[-40:]) if past_vocab_raw else 'ninguna'

    prompt = CONTENT_PROMPT_TEMPLATE.format(
        topic=topic,
        edition_num=edition_num,
        past_vocab=past_vocab,
    )

    payload = {
        'model': LLM_MODEL,
        'messages': [
            {'role': 'system', 'content': 'Eres un asistente que genera contenido educativo en español. Respondes siempre en JSON válido.'},
            {'role': 'user', 'content': prompt},
        ],
        'temperature': 0.7,
        'max_tokens': 4000,
    }

    headers = {}
    if LLM_API_KEY:
        headers['Authorization'] = f'Bearer {LLM_API_KEY}'

    logger.info(f'Generating content for edition {edition_num}, topic: {topic}')

    try:
        response = requests.post(LLM_API_URL, json=payload, headers=headers, timeout=120)
        response.raise_for_status()
        result = response.json()
        text = result['choices'][0]['message']['content'].strip()

        # Strip markdown code fences if present
        if text.startswith('```'):
            text = re.sub(r'^```\w*\n?', '', text)
            text = re.sub(r'\n?```$', '', text)

        content = json.loads(text)
        content['edition'] = edition_num
        content['date'] = str(date.today())
        content['topic'] = topic

        # Validate required fields
        required = ['lectura_text', 'vocabulario', 'translation_text',
                    'reto_main_question', 'reto_supporting_questions',
                    'reto_expressions']
        for field in required:
            if field not in content:
                raise ValueError(f'Missing required field: {field}')

        logger.info(f'Content generated successfully: {len(content["vocabulario"])} vocab items')
        return content

    except requests.RequestException as e:
        logger.error(f'LLM API error: {e}')
        raise
    except json.JSONDecodeError as e:
        logger.error(f'JSON parse error: {e}')
        raise
    except Exception as e:
        logger.error(f'Content generation error: {e}')
        raise


# ---------------------------------------------------------------------------
# Rendering — PIL image to monochrome bitmap
# ---------------------------------------------------------------------------

def _get_font(path, size):
    """Load a font, falling back to default."""
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _text_width(draw, text, font):
    """Get text width in pixels."""
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0]


def _text_height(font):
    """Get text height for a font."""
    try:
        bbox = font.getbbox('Ágpy')
        return bbox[3] - bbox[1]
    except Exception:
        return font.size + 4


def _wrap_text(text, draw, font, max_width):
    """Word-wrap text to fit within max_width pixels."""
    words = text.split()
    lines = []
    current_line = []

    for word in words:
        test_line = ' '.join(current_line + [word])
        w = _text_width(draw, test_line, font)
        if w <= max_width or not current_line:
            current_line.append(word)
        else:
            lines.append(' '.join(current_line))
            current_line = [word]

    if current_line:
        lines.append(' '.join(current_line))

    return lines


def _draw_section_header(draw, y, text, w, font):
    """Draw an inverted section header bar with white text on black."""
    h = _text_height(font) + 6
    draw.rectangle([0, y, PRINT_WIDTH, y + h], fill=0)
    draw.text((PRINT_MARGIN + 4, y + 3), text, fill=255, font=font)
    return h


def _draw_illustration(draw, x, y, w, h, topic):
    """Draw a simple, topic-relevant monochrome illustration."""
    # Pick style based on topic keywords
    topic_lower = topic.lower()

    if any(k in topic_lower for k in ['sol', 'planeta', 'luna', 'estrella', 'astronomía', 'cósmico', 'sistema solar']):
        # Celestial body
        cx, cy = w // 2, h // 2
        r = min(h, w) // 4
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=0, width=2)
        if 'luna' in topic_lower:
            draw.ellipse([cx - r + 4, cy - r + 2, cx + r - 4, cy + r - 2], fill=0)
            draw.ellipse([cx - r + 8, cy - r + 4, cx - r + 16, cy - r + 12], fill=255)
    elif any(k in topic_lower for k in ['montaña', 'sierra', 'mountain']):
        draw.polygon([(x, y + h), (x, y + h * 2 // 3), (x + w // 4, y + h // 3),
                      (x + w // 2, y + h * 2 // 3), (x + w * 3 // 4, y + h // 2),
                      (x + w, y + h * 2 // 3), (x + w, y + h)], fill=0)
        draw.ellipse([x + w * 3 // 4, y, x + w * 3 // 4 + 10, y + 10], fill=0)
    elif any(k in topic_lower for k in ['mar', 'oceano', 'agua', 'océano', 'ola', 'costa', 'playa', 'isla']):
        # Waves
        for offset in [0, 6, 12]:
            points = [(x + i, y + h // 2 + offset + int(6 * math.sin(i * 0.15)))
                      for i in range(0, w, 3)]
            if len(points) > 1:
                draw.line(points, fill=0, width=2)
    elif any(k in topic_lower for k in ['comida', 'gastronomía', 'cocina', 'receta', 'paella', 'tortilla', 'gazpacho', 'postre', 'pan', 'café', 'chocolate', 'vino', 'aceite']):
        # Plate/bowl
        cx, cy = x + w // 2, y + h // 2
        r = min(h, w) // 3
        draw.ellipse([cx - r, cy - r // 2, cx + r, cy + r // 2], outline=0, width=2)
        draw.arc([cx - r, cy - r, cx + r, cy + r], 180, 360, fill=0, width=2)
    elif any(k in topic_lower for k in ['edificio', 'catedral', 'iglesia', 'castillo', 'ciudad', 'alhambra', 'prado', 'museo', 'toledo', 'barcelona']):
        # Building silhouette
        draw.rectangle([x + w // 4, y + h // 3, x + w * 3 // 4, y + h], fill=0)
        draw.polygon([(x + w // 4, y + h // 3), (x + w // 2, y), (x + w * 3 // 4, y + h // 3)], fill=0)
    elif any(k in topic_lower for k in ['planta', 'jardín', 'flor', 'bosque', 'naturaleza', 'árbol', 'parque']):
        # Leaf
        cx, cy = x + w // 2, y + h // 2
        draw.ellipse([cx - 12, cy - 6, cx + 12, cy + 6], outline=0, width=2)
        draw.line([cx - 12, cy, cx + 12, cy], fill=0, width=1)
    elif any(k in topic_lower for k in ['música', 'flamenco', 'guitarra', 'instrumento']):
        # Musical note
        cx, cy = x + w // 2, y + h // 2
        draw.ellipse([cx - 6, cy - 3, cx + 6, cy + 3], fill=0)
        draw.line([cx + 5, cy, cx + 5, cy - 12], fill=0, width=2)
        draw.line([cx + 5, cy - 12, cx + 12, cy - 10], fill=0, width=2)
    elif any(k in topic_lower for k in ['tren', 'metro', 'transporte', 'camino', 'viaje']):
        # Train silhouette
        draw.rectangle([x + w // 4, y + h // 3, x + w * 3 // 4, y + h * 2 // 3], fill=0)
        draw.rectangle([x + w // 4, y + h // 3, x + w * 3 // 4, y + h], outline=0, width=1)
        # Wheels
        draw.ellipse([x + w // 3, y + h * 3 // 4, x + w // 3 + 8, y + h * 3 // 4 + 8], fill=0)
        draw.ellipse([x + w * 2 // 3, y + h * 3 // 4, x + w * 2 // 3 + 8, y + h * 3 // 4 + 8], fill=0)
    elif any(k in topic_lower for k in ['libro', 'biblioteca', 'quijote', 'cervantes', 'literatura', 'poeta', 'lorca']):
        # Book
        draw.rectangle([x + w // 3, y + h // 4, x + w * 2 // 3, y + h * 3 // 4], outline=0, width=2)
        draw.line([x + w // 2, y + h // 4, x + w // 2, y + h * 3 // 4], fill=0, width=1)
        for i in range(1, 3):
            draw.line([x + w // 3 + 3, y + h // 4 + i * 5, x + w * 2 // 3 - 3, y + h // 4 + i * 5], fill=0, width=1)
    elif any(k in topic_lower for k in ['perro', 'caballo', 'animal', 'pájaro', 'caballo']):
        # Simple animal silhouette (dog)
        draw.ellipse([x + w // 3, y + h // 3, x + w * 2 // 3, y + h * 2 // 3], fill=0)
        draw.ellipse([x + w * 2 // 3, y + h // 4, x + w * 3 // 4, y + h // 2], fill=0)
    elif any(k in topic_lower for k in ['energía', 'electricidad', 'internet', 'tecnología', 'robot', 'inteligencia artificial', 'cambio climático']):
        # Gear/circuit
        cx, cy = x + w // 2, y + h // 2
        r = 8
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=0, width=2)
        for angle in range(0, 360, 60):
            rad = math.radians(angle)
            x1 = cx + int(r * math.cos(rad))
            y1 = cy + int(r * math.sin(rad))
            x2 = cx + int((r + 4) * math.cos(rad))
            y2 = cy + int((r + 4) * math.sin(rad))
            draw.line([x1, y1, x2, y2], fill=0, width=2)
    else:
        # Default: decorative diamond
        cx, cy = x + w // 2, y + h // 2
        s = 10
        draw.polygon([(cx, cy - s), (cx + s, cy), (cx, cy + s), (cx - s, cy)], outline=0, width=2)
        draw.line([cx - s, cy, cx + s, cy], fill=0, width=1)


def _draw_microphone_icon(draw, cx, cy):
    """Draw a small microphone icon."""
    r = 4
    # Mic body
    draw.rounded_rectangle([cx - r, cy - r, cx + r, cy + r + 2], radius=r, fill=0)
    # Stand
    draw.line([cx, cy + r + 2, cx, cy + r + 7], fill=0, width=2)
    # Base
    draw.line([cx - 5, cy + r + 7, cx + 5, cy + r + 7], fill=0, width=2)


def render_newspaper(content):
    """Render the newspaper content as a monochrome PIL image.

    Layout designed for 80mm thermal paper (576px wide).
    Uses larger fonts for readability on thermal paper.
    """
    margin = PRINT_MARGIN
    inner_w = USABLE_WIDTH  # 544 px
    col_gap = 12
    col_w = (inner_w - col_gap) // 2  # ~266 px per column

    # --- Fonts (sized for readability on 203dpi thermal paper) ---
    # Body text at 24px = ~3mm — readable on thermal paper
    font_title = _get_font(FONT_SERIF_BOLD, 44)          # Masthead title (~5.5mm)
    font_subtitle = _get_font(FONT_SERIF_ITALIC, 22)      # Tagline (~2.8mm)
    font_meta = _get_font(FONT_SANS, 18)                  # Date/edition/level (~2.3mm)
    font_section = _get_font(FONT_SANS_BOLD, 20)         # Section headers in inverted bar (~2.5mm)
    font_headline = _get_font(FONT_SERIF_BOLD, 28)        # Article headline (~3.5mm)
    font_body = _get_font(FONT_SANS, 24)                 # Body text (~3mm) — readable!
    font_body_bold = _get_font(FONT_SANS_BOLD, 24)        # Bold body text
    font_translation = _get_font(FONT_SANS, 22)           # German translation (~2.8mm)
    font_vocab_word = _get_font(FONT_SANS_BOLD, 18)       # Vocab: Spanish word (~2.3mm)
    font_vocab_trans = _get_font(FONT_SANS, 18)            # Vocab: German translation
    font_reto = _get_font(FONT_SANS, 24)                  # Reto body text (~3mm)
    font_reto_bold = _get_font(FONT_SANS_BOLD, 24)        # Reto bold labels
    font_expression = _get_font(FONT_SERIF_ITALIC, 20)   # Useful expressions (~2.5mm)

    # --- Layout constants (matched to larger fonts) ---
    line_h_body = 30        # Body text line height (24px font + 6px leading)
    line_h_trans = 28        # Translation line height (22px font + 6px leading)
    line_h_vocab = 24        # Vocab line height (18px font + 6px leading)
    line_h_reto = 30        # Reto line height (24px font + 6px leading)
    para_gap = 8             # Gap between paragraphs
    section_gap = 14        # Gap between sections
    header_h = 20           # Section header bar height

    # --- Build the image in a single pass ---
    # Pre-compute all wrapped text to know heights
    today = date.today()
    date_str = today.strftime('%d.%m.%Y')

    headline = content.get('lectura_title', content.get('topic', ''))
    headline_lines = _wrap_text(headline, ImageDraw.Draw(Image.new('L', (1, 1))), font_headline, inner_w)

    lectura_text = content.get('lectura_text', '')
    # We'll render with inline bold for **marked** words
    # For wrapping, strip the markers first to get plain text
    lectura_clean = re.sub(r'\*\*', '', lectura_text)
    # Create a temp draw for wrapping
    _tmp_draw = ImageDraw.Draw(Image.new('L', (1, 1)))
    lectura_lines = _wrap_text(lectura_clean, _tmp_draw, font_body, inner_w)

    vocab = content.get('vocabulario', [])
    num_vocab = min(len(vocab), 12)
    vocab_rows = (num_vocab + 1) // 2

    translation_text = content.get('translation_text', '')
    trans_title = content.get('translation_title', '')
    trans_title_lines = _wrap_text(trans_title, _tmp_draw, font_headline, inner_w) if trans_title else []
    translation_lines = _wrap_text(translation_text, _tmp_draw, font_translation, inner_w)

    reto_q = content.get('reto_main_question', '')
    reto_q_lines = _wrap_text(reto_q, _tmp_draw, font_reto, inner_w - 16)
    sqs = content.get('reto_supporting_questions', [])[:4]
    sq_lines = []
    for sq in sqs:
        sq_lines.extend(_wrap_text(f'• {sq}', _tmp_draw, font_reto, inner_w - 12))
    exprs = content.get('reto_expressions', [])[:6]
    expr_lines = []
    for expr in exprs:
        expr_lines.extend(_wrap_text(f'› {expr}', _tmp_draw, font_expression, inner_w - 12))

    # Calculate total height
    y_total = margin
    # Masthead
    y_total += 34 + 20 + 16 + 16 + 4  # title + subtitle + meta + topic + gap
    # Illustration
    y_total += 30 + section_gap
    # Section 1: Lectura
    y_total += header_h + para_gap + len(headline_lines) * 22 + para_gap + len(lectura_lines) * line_h_body + section_gap
    # Section 2: Vocabulario
    y_total += header_h + para_gap + vocab_rows * line_h_vocab + section_gap
    # Section 3: En alemán
    y_total += header_h + para_gap
    if trans_title_lines:
        y_total += len(trans_title_lines) * 22 + para_gap
    y_total += len(translation_lines) * line_h_trans + section_gap
    # Section 4: Reto del día
    y_total += header_h + para_gap + 18 + para_gap + 16 + len(reto_q_lines) * line_h_reto + para_gap + 16 + len(sq_lines) * line_h_reto + para_gap + 16 + len(expr_lines) * 17 + section_gap
    y_total += margin + 20  # bottom margin + safety

    # Create image
    img = Image.new('L', (PRINT_WIDTH, y_total), color=255)
    draw = ImageDraw.Draw(img)

    # --- Draw content ---
    y = margin

    # ═══ MASTHEAD ═══
    # Top border line
    draw.line([margin, y, PRINT_WIDTH - margin, y], fill=0, width=2)
    y += 4

    # Title
    draw.text((margin, y), '«Un poco de español»', fill=0, font=font_title)
    y += 34

    # Subtitle
    draw.text((margin, y), 'Cada día un poco mejor', fill=0, font=font_subtitle)
    y += 20

    # Meta line
    meta = f'Edición nº {content.get("edition", "?")}  ·  {date_str}  ·  {content.get("level", "A2/B1")}'
    draw.text((margin, y), meta, fill=0, font=font_meta)
    y += 16

    # Topic line
    topic_text = content.get('topic', '')
    draw.text((margin, y), f'Tema: {topic_text}', fill=0, font=font_meta)
    y += 16

    # Thin separator
    draw.line([margin, y, PRINT_WIDTH - margin, y], fill=0, width=1)
    y += 4

    # Illustration
    illus_h = 28
    _draw_illustration(draw, margin, y, inner_w, illus_h, topic_text)
    y += illus_h + section_gap

    # ═══ SECTION 1: LECTURA ═══
    y += _draw_section_header(draw, y, '01 — Lectura', inner_w, font_section)
    y += para_gap

    # Headline
    for line in headline_lines:
        draw.text((margin, y), line, fill=0, font=font_headline)
        y += 34  # 28px font + 6px leading
    y += para_gap

    # Body text with inline bold for **marked** words
    # We process the text word by word, tracking position on each line
    # Bold words (marked with **) are drawn in font_body_bold
    bold_words = set()
    for v in vocab:
        w = v.get('word', '').strip()
        if w:
            bold_words.add(w.lower())

    # Parse the text into segments
    tokens = re.split(r'(\*\*\w+.*?\*\*)', lectura_text)
    # Build word list with bold flag
    words_list = []  # (word, is_bold)
    for token in tokens:
        if token.startswith('**') and token.endswith('**'):
            clean = token[2:-2]
            for w in clean.split():
                words_list.append((w, True))
        else:
            for w in token.split():
                words_list.append((w, False))

    # Render word by word with wrapping
    current_x = margin
    line_max = inner_w
    space_w = _text_width(draw, ' ', font_body)

    for word, is_bold in words_list:
        font_use = font_body_bold if is_bold else font_body
        ww = _text_width(draw, word, font_use)

        if current_x + ww > margin + line_max and current_x > margin:
            # Wrap to next line
            current_x = margin
            y += line_h_body

        draw.text((current_x, y), word, fill=0, font=font_use)
        current_x += ww + space_w

    y += line_h_body + para_gap + section_gap

    # ═══ SECTION 2: VOCABULARIO ═══
    y += _draw_section_header(draw, y, '02 — Vocabulario', inner_w, font_section)
    y += para_gap

    # Two-column layout
    col_x1 = margin
    col_x2 = margin + col_w + col_gap
    col_inner_w = col_w - 8  # padding inside each column

    for i, vitem in enumerate(vocab[:12]):
        col = i % 2
        row = i // 2
        cx = col_x1 if col == 0 else col_x2
        cy = y + row * line_h_vocab

        word = vitem.get('word', '')
        trans = vitem.get('translation', '')

        # Draw word in bold
        draw.text((cx, cy), word, fill=0, font=font_vocab_word)
        ww = _text_width(draw, word + ' — ', font_vocab_word)
        # Draw translation in regular
        # Truncate if too long for the column
        max_trans_w = col_inner_w - ww
        trans_display = trans
        if _text_width(draw, trans, font_vocab_trans) > max_trans_w:
            # Truncate with ellipsis
            while _text_width(draw, trans_display + '…', font_vocab_trans) > max_trans_w and len(trans_display) > 3:
                trans_display = trans_display[:-1]
            trans_display += '…'

        draw.text((cx + ww, cy), trans_display, fill=0, font=font_vocab_trans)

    y += vocab_rows * line_h_vocab + para_gap + section_gap

    # ═══ SECTION 3: EN ALEMÁN ═══
    y += _draw_section_header(draw, y, '03 — En alemán', inner_w, font_section)
    y += para_gap

    # Translation title
    if trans_title_lines:
        for line in trans_title_lines:
            draw.text((margin, y), line, fill=0, font=font_headline)
            y += 34
        y += para_gap

    # Translation body
    for line in translation_lines:
        draw.text((margin, y), line, fill=0, font=font_translation)
        y += line_h_trans
    y += para_gap + section_gap

    # ═══ SECTION 4: RETO DEL DÍA ═══
    # Draw with a frame border
    frame_top = y
    y += _draw_section_header(draw, y, '04 — Reto del día', inner_w, font_section)
    y += para_gap

    # Mic icon and prompt
    _draw_microphone_icon(draw, margin + 6, y + 4)
    draw.text((margin + 18, y), '¡Habla durante 2 minutos!', fill=0, font=font_reto_bold)
    y += 22 + para_gap

    # Main question
    draw.text((margin, y), 'Pregunta principal:', fill=0, font=font_reto_bold)
    y += 18
    for line in reto_q_lines:
        draw.text((margin + 8, y), line, fill=0, font=font_reto)
        y += line_h_reto
    y += para_gap

    # Supporting questions
    draw.text((margin, y), 'Preguntas de apoyo:', fill=0, font=font_reto_bold)
    y += 18
    for line in sq_lines:
        draw.text((margin + 4, y), line, fill=0, font=font_reto)
        y += line_h_reto
    y += para_gap

    # Expressions
    draw.text((margin, y), 'Expresiones útiles:', fill=0, font=font_reto_bold)
    y += 18
    for line in expr_lines:
        draw.text((margin + 4, y), line, fill=0, font=font_expression)
        y += 26  # 20px font + 6px leading

    # Draw frame around the entire reto section — outline only, no fill
    frame_bottom = y + 4
    # Draw only the 1px border, preserving content inside
    # Use four lines instead of rectangle to avoid fill erasing content
    fx0 = margin - 2
    fx1 = PRINT_WIDTH - margin + 2
    draw.line([fx0, frame_top, fx1, frame_top], fill=0, width=1)       # top
    draw.line([fx0, frame_bottom, fx1, frame_bottom], fill=0, width=1) # bottom
    draw.line([fx0, frame_top, fx0, frame_bottom], fill=0, width=1)    # left
    draw.line([fx1, frame_top, fx1, frame_bottom], fill=0, width=1)    # right

    y = frame_bottom + section_gap + margin

    # Crop to actual content (PIL fills beyond-image area with black,
    # so make sure the image is tall enough before cropping)
    crop_h = y + 5
    if crop_h > img.size[1]:
        # Pad the image with white space if needed
        padded = Image.new('L', (PRINT_WIDTH, crop_h), color=255)
        padded.paste(img, (0, 0))
        img = padded
    img = img.crop((0, 0, PRINT_WIDTH, crop_h))

    logger.info(f'Rendered newspaper: {img.size[0]}x{img.size[1]}px')
    return img


def render_to_bitmap(content):
    """Render content and convert to 1-bit bitmap for ESC/POS."""
    img = render_newspaper(content)
    # Convert to 1-bit (monochrome) with threshold
    img = img.convert('L')
    img = img.point(lambda x: 255 if x > 128 else 0, '1')
    return img


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def print_edition(content, printer=None):
    """Print one edition to the thermal printer."""
    img = render_to_bitmap(content)

    if printer is None:
        printer = Network(PRINTER_IP, timeout=30)
        printer.open()
        should_close = True
    else:
        should_close = False

    try:
        printer.set(align='center', normal_textsize=True)
        printer.image(img)
        printer.cut()
    finally:
        if should_close:
            printer.close()

    logger.info(f'Edition {content.get("edition", "?")} printed successfully')
    return img


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def save_edition(content, img):
    """Save edition content (JSON) and rendered image (PNG) to archive."""
    edition_num = content.get('edition', get_next_edition_number())
    date_str = date.today().strftime('%Y-%m-%d')

    json_path = ARCHIVE_DIR / f'edition_{edition_num:04d}_{date_str}.json'
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(content, f, ensure_ascii=False, indent=2)

    png_path = ARCHIVE_DIR / f'edition_{edition_num:04d}_{date_str}.png'
    # Save the grayscale version for better PNG quality
    if img.mode != 'L':
        img_save = img.convert('L')
    else:
        img_save = img
    img_save.save(str(png_path))

    add_to_history(content.get('topic', ''), edition_num)
    vocab_words = [v.get('word', '') for v in content.get('vocabulario', [])]
    add_to_vocabulary(vocab_words)
    increment_edition_number()

    logger.info(f'Edition {edition_num} archived: {json_path.name}, {png_path.name}')
    return json_path, png_path


# ---------------------------------------------------------------------------
# Duplicate prevention
# ---------------------------------------------------------------------------

def already_printed_today():
    """Check if an edition was already printed today."""
    today_str = str(date.today())
    for f in ARCHIVE_DIR.glob(f'edition_*_{today_str}.json'):
        return True
    return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_and_print(print_if_connected=True):
    """Generate content, render, print, and archive one edition."""
    result = {
        'status': 'error',
        'message': '',
        'edition': None,
        'content': None,
        'json_path': None,
        'png_path': None,
        'printed': False,
    }

    try:
        content = generate_content()
        result['edition'] = content['edition']
        result['content'] = {
            'edition': content['edition'],
            'date': content.get('date'),
            'topic': content.get('topic'),
            'level': content.get('level'),
        }

        img = render_to_bitmap(content)

        if print_if_connected:
            try:
                print_edition(content)
                result['printed'] = True
            except Exception as e:
                logger.warning(f'Print failed (content still archived): {e}')
                result['message'] = f'Print failed: {e}'

        json_path, png_path = save_edition(content, img)
        result['json_path'] = str(json_path)
        result['png_path'] = str(png_path)

        result['status'] = 'success'
        if not result['message']:
            result['message'] = 'Edition generated, printed and archived.'

    except Exception as e:
        result['message'] = str(e)
        logger.error(f'generate_and_print failed: {e}', exc_info=True)

    return result


def generate_preview_only():
    """Generate content and render to PNG without printing."""
    content = generate_content()
    img = render_to_bitmap(content)
    json_path, png_path = save_edition(content, img)
    return content, png_path


def reprint_edition(edition_num):
    """Reprint a previously archived edition by number."""
    pattern = f'edition_{edition_num:04d}_*.png'
    files = list(ARCHIVE_DIR.glob(pattern))
    if not files:
        return {'status': 'error', 'message': f'Edition {edition_num} not found'}

    png_path = files[0]
    img = Image.open(str(png_path)).convert('L')
    img_1bit = img.point(lambda x: 255 if x > 128 else 0, '1')

    printer = Network(PRINTER_IP, timeout=30)
    printer.open()
    try:
        printer.set(align='center', normal_textsize=True)
        printer.image(img_1bit)
        printer.cut()
    finally:
        printer.close()

    return {'status': 'success', 'message': f'Reprinted edition {edition_num}',
            'png_path': str(png_path)}