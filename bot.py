import os
import json
import hashlib
import logging
import re
import html
import subprocess
from email.utils import parsedate_to_datetime

import feedparser
import requests
from PIL import Image, ImageOps
from io import BytesIO
from urllib.parse import urlsplit

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL = os.getenv("TELEGRAM_CHANNEL_ID", "@nabzehosh1").strip()
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
HISTORY_FILE = "posted.json"
MAX_POSTS = max(1, int(os.getenv("MAX_POSTS_PER_RUN", "1")))

FEEDS = [
    ("MIT Technology Review", "https://www.technologyreview.com/topic/artificial-intelligence/feed/"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("Wired AI", "https://www.wired.com/feed/tag/ai/latest/rss"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/technology-lab"),
    ("404 Media", "https://www.404media.co/rss/"),
    ("OpenAI", "https://openai.com/news/rss.xml"),
    ("Google AI", "https://blog.google/technology/ai/rss/"),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml"),
    ("Anthropic", "https://www.anthropic.com/news/rss.xml"),
    ("Microsoft AI", "https://blogs.microsoft.com/ai/feed/"),
    ("NVIDIA", "https://blogs.nvidia.com/blog/category/generative-ai/feed/"),
]


def load_history():
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            data = json.load(f)
            return set(data if isinstance(data, list) else [])
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def save_history(items):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(items), f, ensure_ascii=False, indent=2)


def clean(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def translate_and_summarize(title, description, source):
    if not GEMINI_KEY:
        logging.error("GEMINI_API_KEY is missing; refusing to publish non-Persian content.")
        return None

    prompt = f"""
تو دبیر ارشد و جسور کانال «نبض هوش» هستی؛ کانالی برای مهم‌ترین، تکان‌دهنده‌ترین و بحث‌برانگیزترین خبرهای هوش مصنوعی.
این خبر را طوری به فارسی بازنویسی کن که اهمیت، پیامد و بخش جنجالیِ مستند آن فوراً روشن شود.
- تیتر باید قوی، کنجکاوی‌برانگیز و دقیق باشد؛ از تیتر خنثی روابط‌عمومی و تبلیغاتی دوری کن.
- اگر خبر درباره رسوایی، شکایت، نقض حریم خصوصی، جعل عمیق، کپی‌رایت، تبعیض، اخراج، نظارت، جنگ، انتخابات، کلاهبرداری، خطر ایمنی یا قدرت انحصاری است، همان محور را برجسته کن.
- ساختار خروجی حرفه‌ای و منسجم باشد: یک تیتر خبری مستقل و سپس یک پاراگراف خلاصه.
- خلاصه دقیقاً ۲ یا ۳ جمله کامل و خوش‌ساخت باشد؛ هر جمله باید فعل و معنای کامل داشته باشد. جمله نیمه‌کاره، عبارت رهاشده یا پایان ناگهانی ممنوع است.
- جمله اول اصل رویداد و عامل آن را روشن کند؛ جمله دوم مهم‌ترین جزئیات یا پیامد را توضیح دهد؛ جمله سوم فقط در صورت وجود اطلاعات مهم و مستند اضافه شود.
- از تکرار تیتر در خلاصه، ترجمه تحت‌اللفظی، عبارت‌های مبهم و اتصال چند خبر نامرتبط در یک جمله پرهیز کن.
- نام اشخاص، سمت‌ها، شرکت‌ها و محصولات را دقیق و با نگارش روان فارسی بیاور؛ اگر نام یا سمت مبهم است، حدس نزن.
- خلاصه کوتاه و دقیق باشد و کل کپشن تلگرام زیر ۱۰۰۰ نویسه بماند.
- لحن جذاب و خبری باشد، اما واقعیت را اغراق نکن، اتهام را قطعی جلوه نده و جزئیاتِ موجودنبوده نساز.
- عنوان را حتماً به فارسی ترجمه کن؛ نام برندها و محصولات شناخته‌شده می‌توانند لاتین بمانند.
- فقط از اطلاعات موجود در متن استفاده کن.
- خروجی فقط یک شیء JSON معتبر با دو کلید title و summary باشد؛ هیچ توضیح یا Markdown اضافه نکن.
منبع: {source}
عنوان اصلی: {title}
متن خبر: {clean(description)[:7000]}
"""
    try:
        response = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
            params={"key": GEMINI_KEY},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.25, "responseMimeType": "application/json"},
            },
            timeout=45,
        )
        if response.status_code == 429:
            logging.error("Gemini quota/rate limit reached (HTTP 429). Stop this run to avoid repeated requests.")
            return "QUOTA_LIMIT", ""
        response.raise_for_status()
        text = response.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text, flags=re.I)
        result = json.loads(text)
        translated_title = clean(result.get("title", ""))
        summary = clean(result.get("summary", ""))

        # A Persian-script check prevents accidental English-only posts.
        if not re.search(r"[\u0600-\u06FF]", translated_title):
            raise ValueError("Gemini returned a title without Persian script")
        if not re.search(r"[\u0600-\u06FF]", summary):
            raise ValueError("Gemini returned a summary without Persian script")
        if len(translated_title) < 8 or len(summary) < 60:
            raise ValueError("Gemini returned incomplete Persian content")
        return translated_title, summary
    except Exception as error:
        logging.exception("Persian translation/summarization failed; skipping article: %s", error)
        return None


def telegram_send(message):
    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={
            "chat_id": CHANNEL,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API returned an unsuccessful response: {payload}")
    return payload




def perceptual_image_hash(image_bytes):
    """Create a size/compression-resistant visual fingerprint for an image."""
    with Image.open(BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source).convert("L")
        image = ImageOps.fit(image, (9, 8), method=Image.Resampling.LANCZOS)
        pixels = list(image.getdata())
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | int(pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return bits


def hashes_are_similar(first, second, max_distance=14):
    """Strictly reject visually similar images, including many resized/cropped variants."""
    return (first ^ second).bit_count() <= max_distance


def extract_image_urls(entry, article_url, limit=2):
    """Select only high-resolution editorial images; prefer the article's own hero image."""
    hero_candidates = []
    article_candidates = []

    # RSS media_content is usually the publisher's editorial image. Ignore
    # media_thumbnail because feeds commonly use tiny logos or generic cards.
    values = entry.get("media_content", []) or []
    if isinstance(values, dict):
        values = [values]
    for item in values:
        if isinstance(item, dict):
            url = item.get("url") or item.get("href")
            mime = item.get("type", "")
            if url and (not mime or mime.startswith("image/")):
                hero_candidates.append(url)

    for item in (entry.get("content", []) or []):
        if isinstance(item, dict):
            article_candidates.extend(re.findall(
                r"""<img[^>]+(?:src|data-src)=["']([^"']+)["']""",
                item.get("value", ""), flags=re.I
            ))
    description = entry.get("summary", "") or entry.get("description", "")
    article_candidates.extend(re.findall(
        r"""<img[^>]+(?:src|data-src)=["']([^"']+)["']""",
        description, flags=re.I
    ))

    # Open Graph / Twitter image is the publisher-designated lead image,
    # so it is preferred over arbitrary images found elsewhere on the page.
    try:
        page = requests.get(
            article_url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; NabzeHoshBot/1.0)"},
            timeout=15
        )
        page.raise_for_status()
        markup = page.text[:700000]
        patterns = [
            r"""<meta[^>]+property=["']og:image(?::url)?["'][^>]+content=["']([^"']+)["']""",
            r"""<meta[^>]+content=["']([^"']+)["'][^>]+property=["']og:image(?::url)?["']""",
            r"""<meta[^>]+name=["']twitter:image(?::src)?["'][^>]+content=["']([^"']+)["']""",
            r"""<meta[^>]+content=["']([^"']+)["'][^>]+name=["']twitter:image(?::src)?["']""",
        ]
        for pattern in patterns:
            hero_candidates.extend(re.findall(pattern, markup, flags=re.I))
    except Exception as error:
        logging.warning("Could not retrieve article hero image from %s: %s", article_url, error)

    candidates = hero_candidates + article_candidates
    results, seen_urls, seen_asset_paths, seen_content, seen_visual = [], set(), set(), set(), []
    rejected_terms = (
        "logo", "avatar", "icon", "favicon", "sprite", "placeholder",
        "default-image", "author", "profile", "tracking", "pixel"
    )

    for raw_url in candidates[:30]:
        if not isinstance(raw_url, str):
            continue
        url = html.unescape(raw_url.strip())
        if not url.startswith(("https://", "http://")):
            continue
        normalized = url.split("#", 1)[0]
        if normalized in seen_urls:
            continue
        seen_urls.add(normalized)

        parsed_url = urlsplit(normalized)
        path_lower = parsed_url.path.lower()
        if any(term in path_lower for term in rejected_terms):
            logging.info("Skipping likely logo/avatar/placeholder image: %s", url)
            continue

        asset_path = (parsed_url.netloc.lower(), parsed_url.path)
        if asset_path in seen_asset_paths:
            continue
        seen_asset_paths.add(asset_path)

        try:
            image_response = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; NabzeHoshBot/1.0)"},
                timeout=15,
                stream=True
            )
            image_response.raise_for_status()
            content_type = image_response.headers.get("Content-Type", "").lower()
            if not content_type.startswith("image/"):
                image_response.close()
                continue

            image_bytes = bytearray()
            total = 0
            for chunk in image_response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > 12 * 1024 * 1024:
                    break
                image_bytes.extend(chunk)
            image_response.close()
            if total < 35 * 1024 or total > 12 * 1024 * 1024:
                logging.info("Skipping low-size or oversized image (%s bytes): %s", total, url)
                continue

            content_hash = hashlib.sha256(image_bytes).hexdigest()
            if content_hash in seen_content:
                continue
            seen_content.add(content_hash)

            # Reject thumbnails, icons, narrow banners and low-resolution assets.
            try:
                with Image.open(BytesIO(image_bytes)) as source_image:
                    image = ImageOps.exif_transpose(source_image)
                    width, height = image.size
                    if width < 640 or height < 360:
                        logging.info("Skipping low-resolution image %sx%s: %s", width, height, url)
                        continue
                    ratio = width / height
                    if ratio < 0.65 or ratio > 2.2:
                        logging.info("Skipping unsuitable image aspect ratio %.2f: %s", ratio, url)
                        continue
                    visual_hash = perceptual_image_hash(bytes(image_bytes))
            except Exception as error:
                logging.info("Skipping unreadable image (%s): %s", error, url)
                continue

            if any(hashes_are_similar(visual_hash, previous) for previous in seen_visual):
                logging.info("Skipping visually duplicated image: %s", url)
                continue

            seen_visual.append(visual_hash)
            results.append(url)
            logging.info("Accepted editorial image %sx%s (%s bytes): %s", width, height, total, url)
        except Exception as error:
            logging.warning("Skipping image that could not be verified (%s): %s", url, error)
            continue

        if len(results) >= limit:
            break

    if not results:
        logging.info("No high-resolution editorial image found for %s", article_url)
    return results


def extract_image_url(entry, article_url):
    """Backward-compatible single-image helper."""
    images = extract_image_urls(entry, article_url, limit=1)
    return images[0] if images else None



def is_direct_video(url, mime=""):
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        return False
    return (str(mime).lower().startswith("video/") or
            bool(re.search(r"\.(mp4|m4v|mov|webm)(?:[?#]|$)", url, flags=re.I)))


def extract_video_url(entry, article_url):
    """Find a direct video file; never treat a YouTube/Vimeo page as an attached video."""
    candidates = []
    for field in ("media_content", "enclosures"):
        values = entry.get(field, []) or []
        if isinstance(values, dict):
            values = [values]
        for item in values:
            if isinstance(item, dict):
                url = item.get("url") or item.get("href")
                mime = item.get("type", "")
                if is_direct_video(url, mime):
                    candidates.append(url)

    for item in (entry.get("content", []) or []):
        if isinstance(item, dict):
            markup = item.get("value", "")
            candidates.extend(re.findall(
                r"""<(?:source|video)[^>]+(?:src|content)=["']([^"']+)["']""",
                markup, flags=re.I
            ))

    for url in candidates:
        if is_direct_video(url):
            return html.unescape(url)

    # Some publishers expose a direct MP4 in Open Graph/Twitter metadata.
    try:
        page = requests.get(
            article_url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; NabzeHoshBot/1.0)"},
            timeout=15
        )
        page.raise_for_status()
        markup = page.text[:500000]
        patterns = [
            r"""<meta[^>]+property=["']og:video(?::secure_url|:url)?["'][^>]+content=["']([^"']+)["']""",
            r"""<meta[^>]+content=["']([^"']+)["'][^>]+property=["']og:video(?::secure_url|:url)?["']""",
            r"""<meta[^>]+name=["']twitter:player:stream["'][^>]+content=["']([^"']+)["']""",
            r"""<meta[^>]+content=["']([^"']+)["'][^>]+name=["']twitter:player:stream["']""",
        ]
        for pattern in patterns:
            match = re.search(pattern, markup, flags=re.I)
            if match:
                url = html.unescape(match.group(1).strip())
                if is_direct_video(url):
                    return url
    except Exception as error:
        logging.warning("Could not retrieve article video from %s: %s", article_url, error)
    return None


def video_has_audio(video_url):
    """Check that the source video contains an audio stream before publishing it."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                video_url,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        has_audio = result.returncode == 0 and "audio" in result.stdout.lower()
        if not has_audio:
            logging.info("Rejecting video without a detectable audio stream: %s", video_url)
        return has_audio
    except FileNotFoundError:
        logging.error("ffprobe is unavailable; refusing to publish an unverified video.")
        return False
    except subprocess.TimeoutExpired:
        logging.warning("Timed out while checking video audio stream: %s", video_url)
        return False
    except Exception as error:
        logging.warning("Could not verify video audio stream (%s): %s", error, video_url)
        return False


def entry_has_video(entry):
    for field in ("media_content", "enclosures"):
        values = entry.get(field, []) or []
        if isinstance(values, dict):
            values = [values]
        for item in values:
            if isinstance(item, dict) and is_direct_video(
                item.get("url") or item.get("href"), item.get("type", "")
            ):
                return True
    return False


def telegram_send_video(video_url, caption):
    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendVideo",
        data={
            "chat_id": CHANNEL,
            "video": video_url,
            "caption": caption,
            "parse_mode": "HTML",
            "supports_streaming": True,
        },
        timeout=90,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram video upload failed: {payload}")
    return payload


def telegram_send_photo(photo_url, caption):
    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
        data={
            "chat_id": CHANNEL,
            "photo": photo_url,
            "caption": caption,
            "parse_mode": "HTML",
        },
        timeout=45,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram photo upload failed: {payload}")
    return payload



def telegram_send_photos(photo_urls, caption):
    """Send 2–3 related photos as one Telegram album, captioning the first item."""
    if len(photo_urls) < 2:
        return telegram_send_photo(photo_urls[0], caption)
    media = []
    for index, photo_url in enumerate(photo_urls[:3]):
        item = {"type": "photo", "media": photo_url}
        if index == 0:
            item["caption"] = caption
            item["parse_mode"] = "HTML"
        media.append(item)
    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMediaGroup",
        data={"chat_id": CHANNEL, "media": json.dumps(media, ensure_ascii=False)},
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram photo album upload failed: {payload}")
    return payload


def entry_timestamp(entry):
    value = entry.get("published") or entry.get("updated") or ""
    try:
        return parsedate_to_datetime(value).timestamp()
    except Exception:
        try:
            return float(entry.get("published_parsed").tm_year) if entry.get("published_parsed") else 0
        except Exception:
            return 0


def tag_for(original_title, source):
    text = f"{original_title} {source}".lower()
    mapping = [
        (("openai", "chatgpt", "gpt"), "OpenAI"),
        (("google", "gemini", "deepmind"), "گوگل"),
        (("anthropic", "claude"), "Anthropic"),
        (("nvidia",), "NVIDIA"),
        (("robot", "robotics"), "رباتیک"),
        (("video", "sora"), "ویدئوساز"),
        (("hugging face",), "HuggingFace"),
    ]
    for keys, tag in mapping:
        if any(key in text for key in keys):
            return tag.replace(" ", "_")
    return "فناوری"


# Prioritize stories with real-world consequences, conflict, or public controversy.
CONTROVERSY_TERMS = [
    "lawsuit", "sued", "court", "copyright", "training data", "privacy", "surveillance",
    "deepfake", "fraud", "scam", "election", "misinformation", "disinformation",
    "bias", "discrimination", "job cuts", "layoffs", "replaced workers", "fired",
    "military", "weapon", "war", "safety", "danger", "risk", "investigation",
    "regulator", "regulation", "ban", "banned", "antitrust", "monopoly",
    "data breach", "leak", "child", "children", "sexual abuse", "manipulated",
    "protest", "backlash", "controversy", "controversial", "whistleblower",
    "blackmail", "extortion", "death", "suicide", "rights", "exploitation"
]

def controversy_score(title, description):
    text = f"{title} {clean(description)}".lower()
    score = sum(2 for term in CONTROVERSY_TERMS if term in text)
    # Give extra weight to stories combining conflict with major public impact.
    high_impact = ("lawsuit", "privacy", "deepfake", "election", "military",
                   "copyright", "layoffs", "safety", "surveillance", "antitrust")
    if any(term in text for term in high_impact):
        score += 2
    return score


def main():
    if not TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN secret")
    if not GEMINI_KEY:
        raise SystemExit("Missing GEMINI_API_KEY secret; Persian-only publishing is enforced.")

    history = load_history()
    candidates = []

    for source, feed_url in FEEDS:
        try:
            parsed = feedparser.parse(feed_url)
            if parsed.bozo and not parsed.entries:
                logging.warning("Feed unavailable: %s (%s)", source, parsed.bozo_exception)
                continue
            for entry in parsed.entries[:15]:
                link = entry.get("link", "").strip()
                original_title = clean(entry.get("title", ""))
                if not link or not original_title:
                    continue
                uid = hashlib.sha256(link.encode("utf-8")).hexdigest()
                if uid in history:
                    continue
                description = entry.get("summary", "") or entry.get("description", "")
                score = controversy_score(original_title, description)
                video_hint = entry_has_video(entry)
                candidates.append((entry, source, original_title, link, uid, description, score, video_hint))
        except Exception as error:
            logging.warning("Feed error %s: %s", source, error)

    logging.info("Collected %s unseen article candidate(s) across feeds.", len(candidates))
    # Controversy is a ranking signal, not a hard gate. A strict score threshold
    # caused entire runs to publish nothing when feeds contained useful AI news
    # without explicit controversy keywords.
    candidates.sort(key=lambda item: (item[7], item[6], entry_timestamp(item[0])), reverse=True)
    if candidates:
        logging.info(
            "Top candidate: source=%s score=%s video_hint=%s title=%s",
            candidates[0][1], candidates[0][6], candidates[0][7], candidates[0][2]
        )

    published = 0
    attempted = 0
    for entry, source, original_title, link, uid, description, score, video_hint in candidates:
        if published >= MAX_POSTS:
            break

        attempted += 1
        logging.info("Processing candidate %s (controversy_score=%s): %s", attempted, score, original_title)
        localized = translate_and_summarize(original_title, description, source)
        if localized and localized[0] == "QUOTA_LIMIT":
            logging.error("Stopping publisher because Gemini quota is exhausted; no more API calls this run.")
            break
        if not localized:
            continue
        persian_title, summary = localized

        # Prefer a real, directly attachable video; fall back to the article image.
        video_url = extract_video_url(entry, link)
        if video_url and not video_has_audio(video_url):
            logging.info("Using image fallback because the detected video has no verified audio: %s", link)
            video_url = None
        image_urls = [] if video_url else extract_image_urls(entry, link, limit=2)
        if not video_url and not image_urls:
            logging.info("Skipping article without a usable video or image: %s", link)
            continue

        hashtags = f"#{tag_for(original_title, source)} #هوش_مصنوعی"
        source_link = f'<a href="{html.escape(link, quote=True)}">Source</a>'
        # Preserve sentence boundaries; never truncate a sentence mid-way.
        sentence_parts = re.split(r"(?<=[.!?؟])\s+", summary.strip())
        complete_sentences = [
            part.strip() for part in sentence_parts
            if part.strip() and re.search(r"[.!?؟]$", part.strip())
        ]
        if len(complete_sentences) < 2:
            logging.info("Skipping article with an incomplete summary: %s", link)
            continue

        caption_limit = 1024
        prefix = f"<b>{html.escape(persian_title)}</b>\n\n"
        suffix = f"\n\n{hashtags}\n{source_link}"
        available = caption_limit - len(prefix) - len(suffix)
        selected_sentences = []
        for sentence in complete_sentences[:3]:
            candidate = " ".join(selected_sentences + [sentence])
            if len(candidate) <= available:
                selected_sentences.append(sentence)
            else:
                break
        if len(selected_sentences) < 2:
            logging.info("Skipping article because two complete sentences do not fit: %s", link)
            continue

        summary = " ".join(selected_sentences)
        caption = prefix + html.escape(summary) + suffix
        if len(caption) > caption_limit:
            logging.warning("Skipping overlong caption rather than cutting a sentence: %s", link)
            continue

        try:
            # Keep media and the complete Persian caption together in one Telegram post.
            if video_url:
                telegram_send_video(video_url, caption)
                media_type = "video"
            else:
                telegram_send_photos(image_urls, caption)
                media_type = "photo album" if len(image_urls) > 1 else "photo"
            history.add(uid)
            published += 1
            logging.info("Published %s post (%s image(s)) from %s: %s",
                         media_type, len(image_urls) if not video_url else 0, source, persian_title)
        except Exception:
            logging.exception("Could not publish media post: %s", link)

    save_history(history)
    logging.info(
        "Finished. Collected %s candidate(s), attempted %s, published %s post(s).",
        len(candidates), attempted, published
    )


if __name__ == "__main__":
    main()
