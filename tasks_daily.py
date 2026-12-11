"""
«Tasks & Decisions» — Daily checklist for 80mm ESC/POS thermal printers.

Renders TickTick due/overdue tasks + Paperclip board decisions
as a monochrome PIL image with checkboxes for crossing off.

Design A style: serif masthead, inverted section bars, clean checklist.
Extension to the existing escposprinter Flask service.
"""

import os
import json
import logging
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

import requests
from PIL import Image, ImageDraw, ImageFont
from escpos.printer import Network

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

PRINTER_IP = '192.168.2.134'
PRINT_WIDTH = 576
PRINT_MARGIN = 20
INNER_W = PRINT_WIDTH - 2 * PRINT_MARGIN

# Paperclip
PAPERCLIP_API_URL = os.environ.get('PAPERCLIP_API_URL', 'http://127.0.0.1:3100')
PAPERCLIP_API_KEY = os.environ.get('PAPERCLIP_API_KEY', '')
PAPERCLIP_COMPANY_ID = '293f3e11-0714-4375-839d-34d00f5374fd'

# TickTick — REST API with stored OAuth token
TICKTICK_TOKEN_FILE = Path(__file__).parent / '.tt_token_full'

# Fonts
F_SERIF_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'
F_SERIF_ITALIC = '/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf'
F_SANS = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
F_SANS_BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
F_MONO = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'


# ---------------------------------------------------------------------------
# Font & text helpers
# ---------------------------------------------------------------------------

def _font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _tw(draw, text, font):
    b = draw.textbbox((0, 0), text, font=font)
    return b[2] - b[0]


def _th(font):
    try:
        b = font.getbbox('Ágpy')
        return b[3] - b[1] + 4
    except Exception:
        return font.size + 4


def _wrap(text, draw, font, max_w):
    words = text.split()
    lines, cl, cw = [], [], 0
    sp = _tw(draw, ' ', font)
    for w in words:
        ww = _tw(draw, w, font)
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


def _sep(draw, y, width=2):
    draw.line([PRINT_MARGIN, y, PRINT_WIDTH - PRINT_MARGIN, y], fill=0, width=width)
    return y + 6


def _header_bar(draw, y, text, font):
    h = _th(font) + 8
    draw.rectangle([PRINT_MARGIN, y, PRINT_WIDTH - PRINT_MARGIN, y + h], fill=0)
    draw.text((PRINT_MARGIN + 6, y + 4), text, fill=255, font=font)
    return y + h + 6


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def fetch_ticktick_tasks():
    """Fetch due/overdue tasks from TickTick using the REST API + stored token.

    Checks the inbox project first (where most due tasks live),
    then all named projects.
    """
    try:
        token_data = json.load(open(TICKTICK_TOKEN_FILE))
        access_token = token_data.get('access_token')
        if not access_token:
            logger.warning("No access_token in .tt_token_full")
            return []

        headers = {'Authorization': f'Bearer {access_token}'}
        all_due = []

        # 1. Check the inbox project first ("inbox" is a special project ID)
        inbox_resp = requests.get(
            'https://api.ticktick.com/open/v1/project/inbox/data',
            headers=headers, timeout=10
        )
        if inbox_resp.status_code == 200:
            inbox_data = inbox_resp.json()
            for t in inbox_data.get('tasks', []):
                if t.get('dueDate'):
                    all_due.append({
                        'title': t.get('title', 'No Title'),
                        'description': t.get('content', ''),
                        'due_date': t.get('dueDate'),
                        'priority': t.get('priority', 0),
                        'status': 'Completed' if t.get('status', 0) == 2 else 'Open',
                        'id': t.get('id', ''),
                        'tags': t.get('tags', []),
                        'project_name': 'Inbox',
                    })

        # 2. Check all named projects via /data endpoint
        resp = requests.get('https://api.ticktick.com/open/v1/project', headers=headers, timeout=10)
        if resp.status_code == 200:
            for proj in resp.json():
                pid = proj.get('id')
                if not pid:
                    continue
                tresp = requests.get(
                    f'https://api.ticktick.com/open/v1/project/{pid}/data',
                    headers=headers, timeout=10
                )
                if tresp.status_code == 200:
                    for t in tresp.json().get('tasks', []):
                        if t.get('dueDate'):
                            all_due.append({
                                'title': t.get('title', 'No Title'),
                                'description': t.get('content', ''),
                                'due_date': t.get('dueDate'),
                                'priority': t.get('priority', 0),
                                'status': 'Completed' if t.get('status', 0) == 2 else 'Open',
                                'id': t.get('id', ''),
                                'tags': t.get('tags', []),
                                'project_name': proj.get('name', ''),
                            })

        all_due.sort(key=lambda x: x.get('due_date', ''))
        return all_due

    except Exception as e:
        logger.error(f"Error fetching TickTick tasks: {e}")
        return []


def fetch_paperclip_issues():
    """Fetch in_progress and blocked issues from Paperclip board."""
    issues = []
    if not PAPERCLIP_API_KEY:
        logger.warning("PAPERCLIP_API_KEY not set — skipping Paperclip issues")
        return issues

    base = f"{PAPERCLIP_API_URL}/api/companies/{PAPERCLIP_COMPANY_ID}/issues"
    headers = {"Authorization": f"Bearer {PAPERCLIP_API_KEY}"}

    for status in ('in_progress', 'blocked'):
        try:
            resp = requests.get(
                f"{base}?status={status}&limit=20",
                headers=headers,
                timeout=10
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    for issue in data:
                        issues.append({
                            'title': issue.get('title', 'No Title'),
                            'identifier': issue.get('identifier', ''),
                            'status': issue.get('status', status),
                            'priority': issue.get('priority', 'medium'),
                        })
        except Exception as e:
            logger.error(f"Error fetching Paperclip {status} issues: {e}")

    return issues


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_tasks_sheet(ticktick_tasks, paperclip_issues):
    """Render the tasks checklist as a monochrome PIL image (576px wide).

    Args:
        ticktick_tasks: list of dicts with 'title', 'due_date', 'priority', 'status'
        paperclip_issues: list of dicts with 'title', 'identifier', 'status'

    Returns:
        PIL Image (grayscale, 576px wide)
    """
    margin = PRINT_MARGIN
    iw = INNER_W

    # Fonts
    f_mast = _font(F_SERIF_BOLD, 34)
    f_sub = _font(F_SERIF_ITALIC, 18)
    f_meta = _font(F_SANS, 16)
    f_h = _font(F_SANS_BOLD, 20)
    f_body = _font(F_SANS, 24)
    f_small = _font(F_SANS, 18)
    f_small_b = _font(F_SANS_BOLD, 18)
    f_id = _font(F_MONO, 16)

    today = date.today()
    date_str = today.strftime('%A, %d.%m.%Y')

    # Pre-compute wrapped text
    _td = ImageDraw.Draw(Image.new('L', (1, 1)))

    # TickTick items
    tt_items = []
    for t in ticktick_tasks:
        title = t.get('title', 'No Title')
        due = t.get('due_date', '')
        try:
            dt = datetime.strptime(due, '%Y-%m-%dT%H:%M:%S.%f%z')
            due_str = dt.strftime('%d.%m.')
        except Exception:
            try:
                dt = datetime.strptime(due, '%Y-%m-%dT%H:%M:%S%z')
                due_str = dt.strftime('%d.%m.')
            except Exception:
                due_str = due[:10] if due else ''
        title_lines = _wrap(title, _td, f_body, iw - 28)
        tt_items.append((title_lines, due_str))

    # Paperclip items
    pc_items = []
    for i in paperclip_issues:
        title = i.get('title', 'No Title')
        ident = i.get('identifier', '')
        status = i.get('status', '')
        title_lines = _wrap(title, _td, f_body, iw - 28)
        pc_items.append((title_lines, ident, status))

    # Calculate height
    y = margin
    y += 38 + 20 + 16 + 10  # masthead + sub + date + sep
    y += 20 + 6  # summary

    # TickTick section
    if tt_items:
        y += _th(f_h) + 8
        for title_lines, due_str in tt_items:
            y += 6 + len(title_lines) * 28
            if due_str:
                y += 20
            y += 10

    # Paperclip section
    if pc_items:
        if tt_items:
            y += 6 + 4
        y += _th(f_h) + 8
        for title_lines, ident, status in pc_items:
            y += 6 + len(title_lines) * 28 + 20 + 10

    if not tt_items and not pc_items:
        y += 40

    y += margin + 20

    # Create image
    img = Image.new('L', (PRINT_WIDTH, int(y)), color=255)
    d = ImageDraw.Draw(img)
    y = margin

    # ═══ MASTHEAD ═══
    d.text((margin, y), 'Tasks & Decisions', fill=0, font=f_mast)
    y += 38
    d.text((margin, y), '— dein Tagesplan', fill=0, font=f_sub)
    y += 20
    d.text((margin, y), date_str, fill=0, font=f_meta)
    y += 16
    y = _sep(d, y, 2)

    # ═══ SUMMARY ═══
    total = len(tt_items) + len(pc_items)
    summary = f'Offen: {total}  |  TickTick: {len(tt_items)}  Paperclip: {len(pc_items)}'
    d.text((margin, y), summary, fill=0, font=f_small_b)
    y += 20 + 6
    y = _sep(d, y, 1)
    y += 4

    # ═══ TICKTICK SECTION ═══
    if tt_items:
        y = _header_bar(d, y, 'TickTick — Fällige Aufgaben', f_h)
        for title_lines, due_str in tt_items:
            y += 6
            # Checkbox
            d.rectangle([margin + 2, y + 2, margin + 18, y + 18], outline=0, width=2)
            tx = margin + 26
            for ln in title_lines:
                d.text((tx, y), ln, fill=0, font=f_body)
                y += 28
            if due_str:
                d.text((tx, y), f'Fällig: {due_str}', fill=0, font=f_small)
                y += 20
            y += 10

    # ═══ PAPERCLIP SECTION ═══
    if pc_items:
        if tt_items:
            y += 6
            y = _sep(d, y, 1)
            y += 4
        y = _header_bar(d, y, 'Paperclip — Board Decisions', f_h)
        for title_lines, ident, status in pc_items:
            y += 6
            d.rectangle([margin + 2, y + 2, margin + 18, y + 18], outline=0, width=2)
            tx = margin + 26
            for ln in title_lines:
                d.text((tx, y), ln, fill=0, font=f_body)
                y += 28
            status_label = 'BLOCKED' if status == 'blocked' else 'IN PROGRESS'
            d.text((tx, y), f'{ident}  [{status_label}]', fill=0, font=f_id)
            y += 20
            y += 10

    # Empty state
    if not tt_items and not pc_items:
        d.text((margin, y + 10), 'Keine offenen Aufgaben :-)', fill=0, font=f_body)
        y += 40

    y += margin
    img = img.crop((0, 0, PRINT_WIDTH, int(y)))
    return img


def render_to_bitmap(img):
    img = img.convert('L')
    img = img.point(lambda x: 255 if x > 128 else 0, '1')
    return img


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def print_tasks(get_due_tasks_fn=None, printer=None):
    """Render and print the tasks checklist.

    Args:
        get_due_tasks_fn: unused (kept for compat).
        printer: existing ESC/POS Network printer (will open if None)

    Returns:
        (img, result_dict)
    """
    ticktick_tasks = fetch_ticktick_tasks()
    paperclip_issues = fetch_paperclip_issues()

    img = render_tasks_sheet(ticktick_tasks, paperclip_issues)
    bitmap = render_to_bitmap(img)

    should_close = False
    if printer is None:
        printer = Network(PRINTER_IP, timeout=30)
        printer.open()
        should_close = True

    try:
        printer.set(align='center', normal_textsize=True)
        printer.image(bitmap)
        printer.cut()
        logger.info('Tasks checklist printed')
    finally:
        if should_close:
            try:
                printer.close()
            except Exception:
                pass

    return img, {"status": "success", "message": "Tasks checklist printed successfully"}


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    print("Rendering tasks checklist...")
    tt = fetch_ticktick_tasks()
    pc = fetch_paperclip_issues()
    print(f"TickTick: {len(tt)}, Paperclip: {len(pc)}")
    img = render_tasks_sheet(tt, pc)
    img.save('/tmp/tasks_preview.png')
    print(f"Preview: /tmp/tasks_preview.png ({img.size})")