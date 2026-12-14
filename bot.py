import os, json, hashlib, logging, re, html
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
import feedparser, requests

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '').strip()
CHANNEL = os.getenv('TELEGRAM_CHANNEL_ID', '@nabzehosh1').strip()
GEMINI_KEY = os.getenv('GEMINI_API_KEY', '').strip()
HISTORY_FILE = 'posted.json'
MAX_POSTS = int(os.getenv('MAX_POSTS_PER_RUN', '3'))

FEEDS = [
 ('OpenAI', 'https://openai.com/news/rss.xml'),
 ('Google AI', 'https://blog.google/technology/ai/rss/'),
 ('Google DeepMind', 'https://deepmind.google/blog/rss.xml'),
 ('Anthropic', 'https://www.anthropic.com/news/rss.xml'),
 ('Microsoft AI', 'https://blogs.microsoft.com/ai/feed/'),
 ('NVIDIA', 'https://blogs.nvidia.com/blog/category/generative-ai/feed/'),
 ('MIT Technology Review', 'https://www.technologyreview.com/topic/artificial-intelligence/feed/'),
 ('The Verge AI', 'https://www.theverge.com/rss/ai-artificial-intelligence/index.xml'),
 ('TechCrunch AI', 'https://techcrunch.com/category/artificial-intelligence/feed/'),
 ('Hugging Face', 'https://huggingface.co/blog/feed.xml'),
]


def load_history():
    try:
        with open(HISTORY_FILE, encoding='utf-8') as f:
            data = json.load(f)
            return set(data if isinstance(data, list) else [])
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def save_history(items):
    with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
        json.dump(sorted(items), f, ensure_ascii=False, indent=2)


def clean(text):
    text = re.sub(r'<[^>]+>', ' ', text or '')
    return re.sub(r'\s+', ' ', html.unescape(text)).strip()


def summarize(title, description, source):
    raw = clean(description)
    if GEMINI_KEY:
        try:
            prompt = ('این خبر هوش مصنوعی را برای کانال فارسی «نبض هوش» خلاصه کن. '
                      'فارسی روان و دقیق، ۳ تا ۵ جمله. ادعای اضافه نساز. '
                      'اگر جزئیات کافی نیست، محتاط باش. فقط متن خلاصه را بده.\n'
                      f'منبع: {source}\nعنوان: {title}\nمتن: {raw[:5000]}')
            r = requests.post(
                f'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_KEY}',
                json={'contents': [{'parts': [{'text': prompt}]}]}, timeout=35)
            r.raise_for_status()
            return r.json()['candidates'][0]['content']['parts'][0]['text'].strip()
        except Exception as e:
            logging.warning('Gemini failed; using extractive fallback: %s', e)
    if not raw:
        return 'یک خبر تازه در حوزه هوش مصنوعی منتشر شده است. برای جزئیات و شرایط انتشار، متن منبع را ببینید.'
    sentences = re.split(r'(?<=[.!?])\s+', raw)
    return ' '.join(sentences[:3])[:850]


def telegram_send(text):
    url = f'https://api.telegram.org/bot{TOKEN}/sendMessage'
    r = requests.post(url, json={
        'chat_id': CHANNEL, 'text': text, 'parse_mode': 'HTML',
        'disable_web_page_preview': False
    }, timeout=30)
    if not r.ok:
        raise RuntimeError(f'Telegram API error {r.status_code}: {r.text[:500]}')
    return r.json()


def main():
    if not TOKEN:
        raise SystemExit('Missing TELEGRAM_BOT_TOKEN secret')
    history = load_history()
    candidates = []
    for source, feed_url in FEEDS:
        try:
            parsed = feedparser.parse(feed_url)
            if parsed.bozo and not parsed.entries:
                logging.warning('Feed unavailable: %s (%s)', source, parsed.bozo_exception)
                continue
            for entry in parsed.entries[:12]:
                link = entry.get('link', '').strip()
                title = clean(entry.get('title', ''))
                if not link or not title:
                    continue
                uid = hashlib.sha256(link.encode()).hexdigest()
                if uid in history:
                    continue
                desc = entry.get('summary', '') or entry.get('description', '')
                candidates.append((entry, source, title, link, uid, desc))
        except Exception as e:
            logging.warning('Feed error %s: %s', source, e)
    # Prefer recent entries where publication dates are parseable.
    def sort_key(item):
        try:
            dt = parsedate_to_datetime(item[0].get('published', item[0].get('updated', '')))
            return dt.timestamp()
        except Exception:
            return 0
    candidates.sort(key=sort_key, reverse=True)
    posted = 0
    for entry, source, title, link, uid, desc in candidates:
        if posted >= MAX_POSTS:
            break
        summary = summarize(title, desc, source)
        caption = (f'<b>{html.escape(title)}</b>\n\n{html.escape(summary)}\n\n'
                   f'🔎 <a href="{html.escape(link, quote=True)}">منبع خبر</a>\n'
                   f'#{tag_for(title)} #هوش_مصنوعی\n\n'
                   f'<i>نبض هوش | اخبار هوش مصنوعی</i>')
        try:
            telegram_send(caption)
            history.add(uid)
            posted += 1
            logging.info('Posted: %s', title)
        except Exception:
            logging.exception('Could not publish: %s', title)
    save_history(history)
    logging.info('Finished. Published %s post(s).', posted)


def tag_for(title):
    t = title.lower()
    mapping = [
        (('openai', 'chatgpt', 'gpt'), 'OpenAI'),
        (('google', 'gemini', 'deepmind'), 'گوگل'),
        (('anthropic', 'claude'), 'Anthropic'),
        (('nvidia',), 'NVIDIA'),
        (('robot', 'robotics'), 'رباتیک'),
        (('video', 'sora'), 'ویدئوساز'),
    ]
    for keys, tag in mapping:
        if any(k in t for k in keys):
            return tag.replace(' ', '_')
    return 'فناوری'

if __name__ == '__main__':
    main()
