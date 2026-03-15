import re
import requests
from bs4 import BeautifulSoup
from telethon import TelegramClient
from db.messages_repo import search_messages_by_keyword
from crawler.preprocessor import preprocess_messages
from summarizer.gemini_client import generate
from summarizer.rate_limiter import acquire
from summarizer.prompt_builder import build_news_prompt
from bot.formatters import split_message
from utils.logger import logger

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}
_URL_RE = re.compile(r"https?://\S+")


def _fetch_article(url: str) -> str:
    """URL에서 기사 본문 추출"""
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # 불필요한 태그 제거
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "iframe"]):
            tag.decompose()

        # 본문 추출 시도 순서
        for selector in [
            "article",
            '[class*="article-body"]',
            '[class*="article_body"]',
            '[class*="content-body"]',
            '[class*="news-body"]',
            "main",
        ]:
            el = soup.select_one(selector)
            if el:
                text = el.get_text(separator="\n", strip=True)
                if len(text) > 200:
                    return text

        # fallback: 전체 body
        body = soup.find("body")
        return body.get_text(separator="\n", strip=True) if body else ""

    except Exception as e:
        raise RuntimeError(f"URL 크롤링 실패: {e}")


def _extract_keywords(text: str) -> list[str]:
    """텍스트에서 검색할 키워드 추출 (단순 명사 기반)"""
    # 2글자 이상 한글 단어 추출 (빈도 기반 상위 5개)
    words = re.findall(r"[가-힣]{2,}", text)
    stopwords = {"있는", "하는", "이번", "위해", "통해", "대한", "관련", "있다", "한다", "된다", "것이", "때문", "으로", "에서", "부터", "까지", "이상", "이하", "이후", "이전"}
    freq: dict[str, int] = {}
    for w in words:
        if w not in stopwords:
            freq[w] = freq.get(w, 0) + 1
    return sorted(freq, key=lambda x: -freq[x])[:5]


async def _get_related_messages(content: str) -> list[dict]:
    """내용 기반 관련 채널 메시지 검색"""
    keywords = _extract_keywords(content)
    all_msgs: list[dict] = []
    seen_ids: set[int] = set()
    for kw in keywords[:3]:  # 상위 3개 키워드만
        msgs = await search_messages_by_keyword(kw, days=7)
        for m in msgs:
            mid = m.get("message_id", 0)
            if mid not in seen_ids:
                seen_ids.add(mid)
                all_msgs.append(m)
    return preprocess_messages(all_msgs)


async def _analyze(event, content: str, label: str) -> None:
    await event.respond(f"🔍 {label} 분석 중...")
    try:
        related = await _get_related_messages(content)
        await acquire()
        system, prompt = build_news_prompt(content, related)
        answer = await generate(prompt, None, system=system)
        for chunk in split_message(answer):
            await event.respond(chunk)
    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
    except Exception as e:
        logger.error(f"뉴스 분석 오류: {e}")
        await event.respond(f"❌ 오류: {e}")


async def news_handler(client: TelegramClient, event) -> None:
    """/news [URL] - URL 기사 분석"""
    parts = event.raw_text.split(maxsplit=1)
    if len(parts) < 2:
        await event.respond("URL을 입력하세요.\n예: /news https://www.hankyung.com/article/...")
        return

    url = parts[1].strip()
    if not _URL_RE.match(url):
        await event.respond("올바른 URL 형식이 아닙니다.\n예: /news https://...")
        return

    try:
        content = _fetch_article(url)
    except RuntimeError as e:
        await event.respond(f"⚠️ {e}")
        return

    if len(content) < 100:
        await event.respond("⚠️ 기사 본문을 가져오지 못했습니다. 직접 텍스트를 붙여넣으려면 /analyze 를 사용하세요.")
        return

    await _analyze(event, content, url[:50])


async def analyze_handler(client: TelegramClient, event) -> None:
    """/analyze [텍스트] - 텍스트 직접 분석"""
    parts = event.raw_text.split(maxsplit=1)
    if len(parts) < 2 or len(parts[1].strip()) < 20:
        await event.respond("분석할 텍스트를 입력하세요 (20자 이상).\n예: /analyze 중국 양회서 AI 경제 공식화...")
        return

    content = parts[1].strip()
    await _analyze(event, content, "텍스트")
