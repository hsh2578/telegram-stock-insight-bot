from __future__ import annotations
"""/chat 질문에서 검색 키워드 + 날짜 범위 + 채널 이름 추출.

OpenAI gpt-4o-mini로 JSON 모드 호출. 실패 시 단순 fallback(질문 단어 그대로 사용).
"""

import asyncio
import json
import re
from dataclasses import dataclass
from openai import OpenAI
import config
from utils.logger import logger


_client: OpenAI | None = None


@dataclass
class ExtractResult:
    keywords: list[str]
    days: int
    channel: str | None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY가 .env에 설정되지 않았습니다")
        _client = OpenAI(api_key=config.OPENAI_API_KEY, timeout=15)
    return _client


_SYSTEM = """당신은 사용자의 주식 관련 자유 질문을 분석해 검색에 필요한 정보를 뽑는 파서입니다.

반드시 다음 JSON 형식으로만 응답하세요 (설명 금지, 다른 텍스트 금지):
{
  "keywords": ["단어1", "단어2", ...],
  "days": 정수,
  "channel": "채널이름" 또는 null
}

규칙:
- keywords: 검색할 핵심 단어 0~6개. 종목명이 있으면 종목코드(숫자)도 함께 포함. 동의어/영문 표기도 같이 추가 가능 (예: "D램" → ["D램", "DRAM"]).
  * "요약해줘", "최근 어때" 같은 일반 질문은 키워드 비우기 ([])
  * 특정 단어·주제·종목 언급이 있으면 그 단어 중심으로 채움
- days: 질문에 시간 표현이 있으면 반영. 없으면 14.
  * "오늘" "하루" → 1
  * "어제" → 2
  * "며칠" "3일" → 3
  * "최근 일주일" "한 주" → 7
  * "2주" "보름" → 14
  * "한 달" "30일" → 30
  * 범위 1~30 사이로 제한
- channel: 질문에 특정 채널명이 명시되면 채널 이름 일부 (부분 매칭). 예: "트럼프 채널" → "트럼프". 없으면 null.

예시:
Q: "삼성전자 최근 실적 어때?"
A: {"keywords":["삼성전자","005930","실적"],"days":14,"channel":null}

Q: "트럼프 채널 오늘 요약해줘"
A: {"keywords":[],"days":1,"channel":"트럼프"}

Q: "트리플아이 채널에서 SK하이닉스 언급"
A: {"keywords":["SK하이닉스","000660","하이닉스"],"days":14,"channel":"트리플아이"}

Q: "30일 D램 낸드 가격 동향"
A: {"keywords":["D램","DRAM","낸드","NAND","가격"],"days":30,"channel":null}

Q: "최근 일주일 반도체 섹터 분위기"
A: {"keywords":["반도체","HBM","DRAM"],"days":7,"channel":null}
"""


async def extract_query_intent(question: str) -> ExtractResult:
    """질문 → (keywords, days, channel). 실패 시 단순 fallback."""
    client = _get_client()

    def _call() -> ExtractResult:
        try:
            resp = client.chat.completions.create(
                model=config.OPENAI_KEYWORD_MODEL,
                messages=[
                    {"role": "system", "content": _SYSTEM},
                    {"role": "user", "content": question},
                ],
                response_format={"type": "json_object"},
                temperature=0.0,
                max_tokens=300,
            )
            raw = resp.choices[0].message.content or "{}"
            data = json.loads(raw)
            kws = data.get("keywords") or []
            days = int(data.get("days") or config.CHAT_DEFAULT_DAYS)
            days = max(1, min(days, 30))
            channel = data.get("channel")
            if isinstance(channel, str):
                channel = channel.strip() or None
            else:
                channel = None
            # keywords 리스트 정리
            if not isinstance(kws, list):
                kws = []
            kws = [str(k).strip() for k in kws if str(k).strip()]
            kws = kws[:6]
            return ExtractResult(keywords=kws, days=days, channel=channel)
        except Exception as e:
            logger.warning(f"키워드 추출 실패, fallback 사용: {e}")
            return _fallback(question)

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _call)


def _fallback(question: str) -> ExtractResult:
    """LLM 실패 시 간단 휴리스틱. 한글 2글자 이상 단어 추출 + 기본 14일."""
    words = re.findall(r"[가-힣A-Za-z0-9]{2,}", question)
    stopwords = {"오늘", "어제", "최근", "요약", "어때", "어떻게", "알려줘",
                 "분석", "해줘", "봐줘", "찾아줘", "채널", "데이터", "관련", "있어", "없어"}
    kws = [w for w in words if w not in stopwords][:5]
    return ExtractResult(keywords=kws, days=config.CHAT_DEFAULT_DAYS, channel=None)
