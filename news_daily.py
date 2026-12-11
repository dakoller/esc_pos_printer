"""
«Heidelberg Daily» — Daily news mini-newspaper for 80mm ESC/POS thermal printers.

Renders weather (Open-Meteo), RSS news (RNZ Heidelberg + Tagesschau),
and Morgenjournal questions as a monochrome PIL image, printed via ESC/POS.

Design A: "Klassische Zeitung" — serif masthead, boxed weather,
inverted section bars, clean typography.

Extension to the existing escposprinter Flask service.
"""

import json
import random
import logging
from datetime import date, datetime
from pathlib import Path

import requests
import feedparser
from PIL import Image, ImageDraw, ImageFont
from escpos.printer import Network

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PRINTER_IP = '192.168.2.134'
PRINT_WIDTH = 576       # 80mm at 203dpi
PRINT_MARGIN = 20       # left/right margin in px
INNER_W = PRINT_WIDTH - 2 * PRINT_MARGIN  # 536px

# Fonts (DejaVu — installed on dkfactory)
F_SERIF_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'
F_SERIF = '/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf'
F_SERIF_ITALIC = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf'
F_SERIF_COND = '/usr/share/fonts/truetype/dejavu/DejaVuSerifCondensed.ttf'
F_SANS = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
F_SANS_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
F_SANS_COND = '/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf'
F_MONO = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'

# RSS feeds
RNZ_FEED = 'https://www.rnz.de/feed/139-RL_Heidelberg_free.xml'
TAGESSCHAU_FEED = 'https://www.tagesschau.de/inland/index~rss2.xml'

# Open-Meteo (no API key needed)
WEATHER_LAT = 49.3988
WEATHER_LON = 8.6724

# Journal questions file
JOURNAL_FILE = Path(__file__).parent / 'morgenjournal_fragen.json'


# ---------------------------------------------------------------------------
# Font & text helpers
# ---------------------------------------------------------------------------

def _font(path, size):
    """Load a font, falling back to default."""
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _text_width(draw, text, font):
    """Width of text in pixels."""
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0]


def _text_height(font):
    """Height of text in pixels."""
    try:
        bbox = font.getbbox('Ágpy')
        return bbox[3] - bbox[1] + 4
    except Exception:
        return font.size + 4


def _wrap(text, draw, font, max_w):
    """Word-wrap text to fit max_w pixels."""
    words = text.split()
    lines, cl, cw = [], [], 0
    sp = _text_width(draw, ' ', font)
    for w in words:
        ww = _text_width(draw, w, font)
        if cw + ww + sp <= max_w:
            cl.append(w)
            cw += ww + sp
        else:
            if cl:
                lines.append(' '.join(cl))
            cl = [w]
            cw = ww + sp
    if cl:
        lines.append(' '.join(cl))
    return lines


def _separator(draw, y, width=2):
    """Draw a horizontal separator line."""
    draw.line([PRINT_MARGIN, y, PRINT_WIDTH - PRINT_MARGIN, y], fill=0, width=width)
    return y + 6


def _header_bar(draw, y, text, font):
    """Draw an inverted section header bar (white text on black)."""
    h = _text_height(font) + 8
    draw.rectangle([PRINT_MARGIN, y, PRINT_WIDTH - PRINT_MARGIN, y + h], fill=0)
    draw.text((PRINT_MARGIN + 6, y + 4), text, fill=255, font=font)
    return y + h + 6


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def fetch_weather():
    """Fetch weather from Open-Meteo (no API key needed)."""
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={WEATHER_LAT}&longitude={WEATHER_LON}"
            f"&current_weather=true"
            f"&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            f"&timezone=Europe%2FBerlin"
        )
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
            logger.warning(f"Weather API returned {resp.status_code}")
            return None

        data = resp.json()
        current = data['current_weather']
        daily = data['daily']

        codes = {
            0: "Klar", 1: "Überwiegend klar", 2: "Teilweise bewölkt", 3: "Bedeckt",
            45: "Nebel", 48: "Reifnebel", 51: "Leichter Nieselregen",
            53: "Mäßiger Nieselregen", 55: "Starker Nieselregen",
            61: "Leichter Regen", 63: "Mäßiger Regen", 65: "Starker Regen",
            71: "Leichter Schneefall", 73: "Mäßiger Schneefall", 75: "Starker Schneefall",
            77: "Schneegriesel", 80: "Regenschauer", 81: "Starke Regenschauer",
            82: "Heftige Regenschauer", 95: "Gewitter", 96: "Gewitter mit Hagel",
            99: "Schweres Gewitter mit Hagel",
        }

        return {
            'temp': int(round(current['temperature'])),
            'desc': codes.get(current['weathercode'], "Unbekannt"),
            'max': int(round(daily['temperature_2m_max'][0])),
            'min': int(round(daily['temperature_2m_min'][0])),
            'rain': daily['precipitation_probability_max'][0],
            'tom_max': int(round(daily['temperature_2m_max'][1])),
            'tom_min': int(round(daily['temperature_2m_min'][1])),
            'tom_rain': daily['precipitation_probability_max'][1],
        }
    except Exception as e:
        logger.error(f"Error fetching weather: {e}")
        return None


def fetch_sunrise_sunset():
    """Fetch sunrise/sunset times."""
    try:
        url = (
            f"https://api.sunrise-sunset.org/json?"
            f"lat={WEATHER_LAT}&lng={WEATHER_LON}&date=today&tzid=Europe/Berlin"
        )
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            results = resp.json()['results']
            # Times come as "8:10:50 AM" — strip seconds, convert to 24h-ish
            sunrise = results['sunrise']
            sunset = results['sunset']
            return sunrise, sunset
    except Exception as e:
        logger.error(f"Error fetching sunrise/sunset: {e}")
    return None, None


def fetch_rss_headlines(url, count=3):
    """Fetch headlines from an RSS feed."""
    try:
        feed = feedparser.parse(url)
        headlines = []
        for entry in feed.entries[:count]:
            title = entry.get('title', '').strip()
            if title:
                headlines.append(title)
        return headlines
    except Exception as e:
        logger.error(f"Error fetching RSS from {url}: {e}")
        return []


def fetch_journal_questions(count=3):
    """Fetch random journal questions from the JSON file."""
    try:
        with open(JOURNAL_FILE, 'r', encoding='utf-8') as f:
            questions = json.load(f)
        return random.sample(questions, min(count, len(questions)))
    except Exception as e:
        logger.error(f"Error loading journal questions: {e}")
        return []


# ---------------------------------------------------------------------------
# Rendering — Design A: "Klassische Zeitung"
# ---------------------------------------------------------------------------

def render_newspaper():
    """Render the daily newspaper as a monochrome PIL image (576px wide).

    Returns the PIL image. Does NOT print — caller handles that.
    """
    margin = PRINT_MARGIN
    iw = INNER_W

    # ── Fonts ──
    f_mast = _font(F_SERIF_BOLD, 36)
    f_sub = _font(F_SERIF_ITALIC, 18)
    f_meta = _font(F_SANS, 16)
    f_h = _font(F_SANS_BOLD, 20)
    f_body = _font(F_SANS, 20)
    f_body_b = _font(F_SANS_BOLD, 20)
    f_small = _font(F_SANS, 16)
    f_wx = _font(F_SANS_BOLD, 18)

    # ── Fetch all data ──
    weather = fetch_weather()
    sunrise, sunset = fetch_sunrise_sunset()
    tag_news = fetch_rss_headlines(TAGESSCHAU_FEED, count=3)
    local_news = fetch_rss_headlines(RNZ_FEED, count=2)

    today = date.today()
    date_str = today.strftime('%A, %d.%m.%Y')

    # ── Pre-compute wrapped text for height calc ──
    _td = ImageDraw.Draw(Image.new('L', (1, 1)))

    tag_wrapped = [_wrap(t, _td, f_body, iw) for t in tag_news]
    local_wrapped = [_wrap(t, _td, f_body, iw) for t in local_news]

    # ── Calculate total height ──
    y = margin
    y += 40 + 20 + 16 + 10          # masthead + sub + meta + sep
    # Weather box
    y += 55 + 10
    # Tagesschau section
    y += _text_height(f_h) + 10
    for tw in tag_wrapped:
        y += len(tw) * 24 + 8
    y += 6
    # Local section
    y += _text_height(f_h) + 10
    for lw in local_wrapped:
        y += len(lw) * 24 + 8
    y += 6
    y += margin + 20  # bottom margin + safety

    # ── Create image ──
    img = Image.new('L', (PRINT_WIDTH, int(y)), color=255)
    d = ImageDraw.Draw(img)
    y = margin

    # ═══ MASTHEAD ═══
    d.text((margin, y), 'Heidelberg Daily', fill=0, font=f_mast)
    y += 40
    d.text((margin, y), 'Ihre Tagesübersicht', fill=0, font=f_sub)
    y += 20
    d.text((margin, y), date_str, fill=0, font=f_meta)
    y += 16
    y = _separator(d, y, 2)

    # ═══ WEATHER BOX ═══
    wx_y = y
    d.rectangle([margin, wx_y, PRINT_WIDTH - margin, wx_y + 55], outline=0, width=2)
    d.text((margin + 8, wx_y + 4), 'WETTER', fill=0, font=f_wx)

    if weather:
        d.text((margin + 8, wx_y + 24),
               f'Aktuell: {weather["temp"]}°C — {weather["desc"]}',
               fill=0, font=f_small)
        d.text((margin + 8, wx_y + 40),
               f'H:{weather["max"]}° / T:{weather["min"]}°  Regen: {weather["rain"]}%',
               fill=0, font=f_small)
        # Tomorrow on right side
        tom_text = f'Morgen: {weather["tom_max"]}°/{weather["tom_min"]}°'
        tom_rain = f'Regen: {weather["tom_rain"]}%'
        tom_w = max(_text_width(d, tom_text, f_small),
                    _text_width(d, tom_rain, f_small))
        d.text((PRINT_WIDTH - margin - 8 - tom_w, wx_y + 24),
               tom_text, fill=0, font=f_small)
        d.text((PRINT_WIDTH - margin - 8 - tom_w, wx_y + 40),
               tom_rain, fill=0, font=f_small)
    else:
        d.text((margin + 8, wx_y + 28), 'Wetterdaten nicht verfügbar', fill=0, font=f_small)

    # Sunrise/sunset in the box if available
    if sunrise and sunset:
        ss_text = f'☀ {sunrise} / ☀ {sunset}'
        ss_w = _text_width(d, ss_text, f_small)
        d.text((PRINT_WIDTH // 2 - ss_w // 2, wx_y + 4), ss_text, fill=0, font=f_small)

    y = wx_y + 55 + 10

    # ═══ TAGESSCHAU — Aktuelle Meldungen ═══
    y = _header_bar(d, y, 'NAL — Aktuelle Meldungen', f_h)
    for t in tag_news:
        lines = _wrap(t, d, f_body, iw)
        for ln in lines:
            d.text((margin, y), ln, fill=0, font=f_body)
            y += 24
        y += 8
    y += 6

    # ═══ RNZ — Heidelberg & Umgebung ═══
    y = _header_bar(d, y, 'RNZ — Heidelberg & Umgebung', f_h)
    for t in local_news:
        lines = _wrap(t, d, f_body, iw)
        for ln in lines:
            d.text((margin, y), ln, fill=0, font=f_body)
            y += 24
        y += 8
    y += 6

    # Bottom margin
    y += margin

    # Crop to actual content height
    img = img.crop((0, 0, PRINT_WIDTH, int(y)))
    return img


def render_to_bitmap(img):
    """Convert grayscale PIL image to 1-bit monochrome for ESC/POS."""
    img = img.convert('L')
    img = img.point(lambda x: 255 if x > 128 else 0, '1')
    return img


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Morgenjournal rendering
# ---------------------------------------------------------------------------

def render_journal(questions):
    """Render the Morgenjournal as a monochrome PIL image.

    Design A style: serif title, inverted header bar, clean typography.
    3 journal questions with 1-4 scale checkboxes.
    """
    margin = PRINT_MARGIN
    iw = INNER_W

    f_mast = _font(F_SERIF_BOLD, 32)
    f_sub = _font(F_SERIF_ITALIC, 18)
    f_meta = _font(F_SANS, 16)
    f_h = _font(F_SANS_BOLD, 20)
    f_body = _font(F_SANS, 20)
    f_body_b = _font(F_SANS_BOLD, 20)
    f_small = _font(F_SANS, 16)
    f_small_b = _font(F_SANS_BOLD, 16)

    today = date.today()
    date_str = today.strftime('%A, %d.%m.%Y')

    _td = ImageDraw.Draw(Image.new('L', (1, 1)))

    items = []
    for q in questions:
        frage = q.get('frage', '')
        min_b = q.get('min_bedeutung', '')
        max_b = q.get('max_bedeutung', '')
        skala_min = str(q.get('skala_min', 1))
        skala_max = str(q.get('skala_max', 4))

        frage_lines = _wrap(frage, _td, f_body_b, iw - 24)
        min_lines = _wrap(skala_min + ': ' + min_b, _td, f_small, iw - 24)
        max_lines = _wrap(skala_max + ': ' + max_b, _td, f_small, iw - 24)
        items.append((frage_lines, min_lines, max_lines))

    # Calculate height
    y = margin
    y += 36 + 20 + 16 + 10  # masthead + sub + date + sep
    y += _text_height(f_h) + 10  # header bar
    for frage_lines, min_lines, max_lines in items:
        y += 8
        y += len(frage_lines) * 24 + 4
        y += len(min_lines) * 18
        y += len(max_lines) * 18
        y += 8
        y += 22  # checkboxes
        y += 14
    y += margin + 20

    img = Image.new('L', (PRINT_WIDTH, int(y)), color=255)
    d = ImageDraw.Draw(img)
    y = margin

    # Masthead
    d.text((margin, y), 'Morgenjournal', fill=0, font=f_mast)
    y += 36
    d.text((margin, y), '— dein taeglicher Check-in', fill=0, font=f_sub)
    y += 20
    d.text((margin, y), date_str, fill=0, font=f_meta)
    y += 16
    y = _separator(d, y, 2)

    # Section header
    y = _header_bar(d, y, '3 Fragen zum Morgen', f_h)

    for i, (frage_lines, min_lines, max_lines) in enumerate(items, 1):
        y += 8

        # Number
        d.text((margin, y), str(i) + '.', fill=0, font=f_body_b)

        # Question text (bold, indented)
        tx = margin + 24
        for ln in frage_lines:
            d.text((tx, y), ln, fill=0, font=f_body_b)
            y += 24
        y += 4

        # Scale descriptions
        for ln in min_lines:
            d.text((margin + 24, y), ln, fill=0, font=f_small)
            y += 18
        for ln in max_lines:
            d.text((margin + 24, y), ln, fill=0, font=f_small)
            y += 18

        y += 8

        # Checkboxes
        d.text((margin + 24, y), '[ ] 1    [ ] 2    [ ] 3    [ ] 4', fill=0, font=f_small_b)
        y += 22

        # Separator between items
        if i < len(items):
            y += 6
            d.line([margin, y, PRINT_WIDTH - margin, y], fill=0, width=1)
            y += 8

    y += margin
    img = img.crop((0, 0, PRINT_WIDTH, int(y)))
    return img


# Printing
# ---------------------------------------------------------------------------

def print_newspaper(printer=None):
    """Render and print the daily newspaper, then cut and print Morgenjournal.

    Args:
        printer: existing ESC/POS Network printer (will open if None)

    Returns:
        (img, result_dict) — the rendered image and a status dict
    """
    img = render_newspaper()
    bitmap = render_to_bitmap(img)

    should_close = False
    if printer is None:
        printer = Network(PRINTER_IP, timeout=30)
        printer.open()
        should_close = True

    errors = []

    try:
        # Print news sheet
        printer.set(align='center', normal_textsize=True)
        printer.image(bitmap)
        printer.cut()
        logger.info('Heidelberg Daily news sheet printed')

        # Print Morgenjournal as a separate sheet (after cut)
        try:
            journal = fetch_journal_questions(count=3)
            if journal:
                journal_img = render_journal(journal)
                journal_bitmap = render_to_bitmap(journal_img)
                printer.set(align='center', normal_textsize=True)
                printer.image(journal_bitmap)
                printer.cut()
                logger.info('Morgenjournal printed')
        except Exception as je:
            err = f'Error printing Morgenjournal: {str(je)}'
            logger.error(err)
            errors.append(err)
            try:
                printer.close()
            except Exception:
                pass

    finally:
        if should_close:
            try:
                printer.close()
            except Exception:
                pass

    if errors:
        return img, {"status": "partial", "message": "Printed with errors", "errors": errors}
    logger.info('Heidelberg Daily + Morgenjournal printed successfully')
    return img, {"status": "success", "message": "Heidelberg Daily + Morgenjournal printed successfully"}


# ---------------------------------------------------------------------------
# CLI entry point (for testing)
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    print("Rendering Heidelberg Daily...")
    img = render_newspaper()
    out_path = '/tmp/heidelberg_daily_preview.png'
    img.save(out_path)
    print(f"Preview saved: {out_path} ({img.size[0]}x{img.size[1]}px)")