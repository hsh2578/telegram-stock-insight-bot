from __future__ import annotations
import asyncio
import base64
import re
from pathlib import Path
from openai import OpenAI
from google import genai
from google.genai import types
from PIL import Image
import io
import config
from utils.logger import logger

_openrouter: OpenAI | None = None
_openai: OpenAI | None = None
_gemini: genai.Client | None = None

OPENROUTER_TIMEOUT = 45   # 초 - OpenRouter 무료 모델은 과부하 가능성 있어서 빨리 손절
LLM_TIMEOUT = 90          # 초 - OpenAI/Gemini는 안정적이라 더 기다려줌
MAX_IMAGE_PX = 768        # 이미지 최대 크기 (메모리 절약)


# ============================================
# 마크다운 제거 필터 (텔레그램 표시 품질 가드)
# ============================================
# 텔레그램은 plain text로 전송하므로 ** / ## / __ 같은 마크다운이
# 그대로 보이면 가독성 저하. 모든 LLM 응답을 이 필터로 정리.

_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*", re.DOTALL)      # **text** → text
_MD_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", re.DOTALL)  # *text* → text
_MD_BOLD_UNDERSCORE_RE = re.compile(r"__(.+?)__", re.DOTALL)  # __text__ → text
_MD_HEADER_RE = re.compile(r"^\s*#{1,6}\s+", re.MULTILINE)    # ## text → text (줄 시작)
_MD_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$", re.MULTILINE)  # --- 수평선 제거
_MD_CODE_FENCE_RE = re.compile(r"^```.*?$", re.MULTILINE)     # ``` 코드펜스 마커 제거 (내용은 유지)
_MD_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")               # `code` → code


def _strip_markdown(text: str) -> str:
    """LLM 응답에서 텔레그램에 깨지는 마크다운 문법 제거.

    - **bold** / __bold__ → bold
    - *italic* → italic
    - ## 헤더 → 헤더
    - ``` 코드펜스 제거
    - `inline code` → inline code
    - --- 수평선 제거
    - | --- | 테이블 헤더/구분선 제거

    유지하는 것:
    - 한글/영문/숫자
    - 이모지
    - 줄바꿈
    - 리스트 기호 (-, ▸, 1. 등)
    """
    if not text:
        return text

    # 코드펜스 마커만 삭제 (내용은 유지)
    text = _MD_CODE_FENCE_RE.sub("", text)
    # 인라인 코드 `x` → x
    text = _MD_INLINE_CODE_RE.sub(r"\1", text)
    # 볼드 **x** → x
    text = _MD_BOLD_RE.sub(r"\1", text)
    # 볼드 __x__ → x
    text = _MD_BOLD_UNDERSCORE_RE.sub(r"\1", text)
    # 이탤릭 *x* → x (단, **x** 는 이미 처리됐고 *를 하나만 쓰는 경우만)
    text = _MD_ITALIC_STAR_RE.sub(r"\1", text)
    # 헤더 ## → 제거
    text = _MD_HEADER_RE.sub("", text)
    # --- 수평선 제거
    text = _MD_HR_RE.sub("", text)

    # 테이블 파이프 구분선 (| --- | --- |) 제거
    text = re.sub(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$", "", text, flags=re.MULTILINE)

    return text


# ============================================
# 종목코드 검증 필터 (LLM 위조 차단)
# ============================================
# LLM (gpt-oss-20b, gpt-4o-mini 모두) 이 채널 데이터에 없는 종목코드를
# 본인 학습 데이터에서 만들어내는 경향이 있음 (예: 폴라리스세원(158298) → 실제 091340).
# stock_master.json 에 등록된 코드만 허용하고, 미등록 코드는 괄호째 제거.

_STOCK_CODE_RE = re.compile(r"\((\d{6})\)")  # (005930) 패턴

_known_codes: set[str] | None = None


def _load_known_codes() -> set[str]:
    """stock_master.json 에서 유효한 종목코드 집합 로드."""
    global _known_codes
    if _known_codes is not None:
        return _known_codes

    import json
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "data" / "stock_master.json"
    codes: set[str] = set()
    try:
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for code in data.get("stocks", {}).values():
                if code and len(code) == 6 and code.isdigit():
                    codes.add(code)
            for code in data.get("aliases", {}).values():
                if code and len(code) == 6 and code.isdigit():
                    codes.add(code)
    except Exception as e:
        logger.warning(f"종목 마스터 로드 실패: {e}")

    _known_codes = codes
    return _known_codes


def _verify_stock_codes(text: str) -> str:
    """LLM 응답에서 종목코드 (6자리 숫자) 를 검증.

    stock_master.json 에 등록된 코드만 유지.
    미등록 코드는 "(코드 미확인)" 으로 교체.

    예: "폴라리스세원(158298)" → "폴라리스세원(코드 미확인)"
    예: "삼성전자(005930)" → 그대로 유지
    """
    known = _load_known_codes()
    if not known:
        return text  # 마스터 로드 실패 시 원본 유지

    def _replace(match: re.Match) -> str:
        code = match.group(1)
        if code in known:
            return match.group(0)  # 유효 → 유지
        else:
            logger.info(f"종목코드 위조 차단: ({code}) → (코드 미확인)")
            return "(코드 미확인)"

    return _STOCK_CODE_RE.sub(_replace, text)


def _get_openrouter() -> OpenAI:
    global _openrouter
    if _openrouter is None:
        _openrouter = OpenAI(
            base_url=config.OPENROUTER_BASE_URL,
            api_key=config.OPENROUTER_API_KEY,
            timeout=OPENROUTER_TIMEOUT,
        )
    return _openrouter


def _get_openai() -> OpenAI:
    global _openai
    if _openai is None:
        if not config.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY가 .env에 설정되지 않았습니다")
        _openai = OpenAI(
            api_key=config.OPENAI_API_KEY,
            timeout=LLM_TIMEOUT,
        )
    return _openai


def _get_gemini() -> genai.Client:
    global _gemini
    if _gemini is None:
        _gemini = genai.Client(api_key=config.GEMINI_API_KEY)
    return _gemini


def _encode_image(path: str) -> tuple[str, str]:
    """이미지를 리사이즈 후 base64 인코딩. (base64, mime_type) 반환"""
    img = Image.open(path)
    img.thumbnail((MAX_IMAGE_PX, MAX_IMAGE_PX))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return b64, "image/jpeg"


async def _call_openrouter(
    prompt: str, image_paths: list[str] | None, system: str | None = None,
) -> str:
    client = _get_openrouter()
    has_images = bool(image_paths)
    models = config.OPENROUTER_VISION_MODELS if has_images else config.OPENROUTER_TEXT_MODELS

    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})

    if has_images:
        content: list = [{"type": "text", "text": prompt}]
        for path in image_paths:
            try:
                b64, mime = _encode_image(path)
                content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64}"}
                })
            except Exception as e:
                logger.warning(f"이미지 인코딩 실패 ({path}): {e}")
        messages.append({"role": "user", "content": content})
    else:
        messages.append({"role": "user", "content": prompt})

    last_error = None
    for model in models:
        try:
            logger.info(f"OpenRouter 시도: {model}")
            def _call(m=model, msgs=messages):
                return client.chat.completions.create(model=m, messages=msgs)
            loop = asyncio.get_event_loop()
            response = await asyncio.wait_for(
                loop.run_in_executor(None, _call),
                timeout=OPENROUTER_TIMEOUT,
            )
            # 응답 구조 검증: choices/content가 비어 있으면 실패로 간주
            if not getattr(response, "choices", None):
                raise ValueError("빈 choices")
            message = response.choices[0].message
            content = getattr(message, "content", None)
            # reasoning 모델 대응: content가 비어있고 reasoning만 있는 경우 reasoning 사용
            if not content or not content.strip():
                reasoning = getattr(message, "reasoning", None)
                if reasoning and reasoning.strip():
                    content = reasoning
                else:
                    raise ValueError("빈 content")
            logger.info(f"OpenRouter 성공: {model} ({len(content)}자)")
            return content
        except asyncio.TimeoutError:
            logger.warning(f"OpenRouter {model} 타임아웃 ({OPENROUTER_TIMEOUT}초)")
            last_error = TimeoutError(f"{model} 타임아웃")
        except Exception as e:
            logger.warning(f"OpenRouter {model} 실패: {e}")
            last_error = e

    raise RuntimeError(f"OpenRouter 모든 모델 실패 ({len(models)}개 시도): {last_error}")


async def _call_openai(
    prompt: str, image_paths: list[str] | None, system: str | None = None,
) -> str:
    """OpenAI GPT-4o-mini 호출 (유료 백업)"""
    client = _get_openai()

    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})

    if image_paths:
        content: list = [{"type": "text", "text": prompt}]
        for path in image_paths:
            try:
                b64, mime = _encode_image(path)
                content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{b64}"}
                })
            except Exception as e:
                logger.warning(f"이미지 인코딩 실패 ({path}): {e}")
        messages.append({"role": "user", "content": content})
    else:
        messages.append({"role": "user", "content": prompt})

    logger.info(f"OpenAI 시도: {config.OPENAI_MODEL}")

    # KIS Tool Calling 정의
    kis_tools = [
        {
            "type": "function",
            "function": {
                "name": "resolve_stock_code",
                "description": "한국 주식 종목명으로 6자리 종목코드를 찾습니다. 예: 삼성전자 → 005930",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "stock_name": {"type": "string", "description": "종목명 (예: 삼성전자, SK하이닉스)"}
                    },
                    "required": ["stock_name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_stock_price",
                "description": "종목코드로 실시간 현재가/PER/PBR/시총/52주 최고최저/거래량을 조회합니다",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "stock_code": {"type": "string", "description": "6자리 종목코드 (예: 005930)"}
                    },
                    "required": ["stock_code"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_investor_trend",
                "description": "한국 종목의 최근 N일간 외국인/기관/개인 순매수 동향을 조회합니다",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "stock_code": {"type": "string", "description": "6자리 종목코드"},
                        "days": {"type": "integer", "description": "조회 일수 (기본 10)", "default": 10},
                    },
                    "required": ["stock_code"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_us_stock_price",
                "description": "미국 주식 현재가/PER/PBR/52주 최고최저/거래량을 조회합니다",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "ticker": {"type": "string", "description": "미국 주식 티커 (예: AAPL, NVDA, MSFT)"},
                        "exchange": {"type": "string", "description": "거래소 코드: NAS=나스닥, NYS=뉴욕, AMS=아멕스", "default": "NAS"},
                    },
                    "required": ["ticker"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_kr_index",
                "description": "KOSPI/KOSDAQ/KOSPI200 지수 현재가·등락률 조회",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "market": {"type": "string", "description": "KOSPI, KOSDAQ, KOSPI200"},
                    },
                    "required": ["market"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_us_index",
                "description": "미국 지수(나스닥/S&P500/다우) 현재가·등락률 조회",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "index": {"type": "string", "description": "NASDAQ, SP500, DOW"},
                    },
                    "required": ["index"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_kr_sector_index",
                "description": "국내 업종별 지수 현재가·등락률 (반도체/자동차/은행/바이오 등)",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "sector": {"type": "string", "description": "반도체, 자동차, 은행, 바이오, 화학, 건설, 증권, 보험, 유통, 통신, 게임 등"},
                    },
                    "required": ["sector"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_investor_flow",
                "description": "KOSPI/KOSDAQ 시장 전체의 외국인·기관·개인 순매수 금액(당일). 개별 종목 아님.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "market": {"type": "string", "description": "KOSPI, KOSDAQ"},
                    },
                    "required": ["market"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_foreign_institution_top",
                "description": "외국인/기관 순매수 상위 종목 리스트 (당일)",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "market": {"type": "string", "description": "KOSPI, KOSDAQ", "default": "KOSPI"},
                        "top_n": {"type": "integer", "description": "상위 N개 (기본 10)", "default": 10},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_usd_krw_rate",
                "description": "USD/KRW 환율 현재가 조회",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]

    def _call():
        return client.chat.completions.create(
            model=config.OPENAI_MODEL,
            messages=messages,
            tools=kis_tools,
            tool_choice="auto",
        )

    loop = asyncio.get_event_loop()

    # Tool Calling 루프: LLM이 tool 요청하면 실행하고 결과 돌려줌
    max_tool_rounds = 5  # 무한 루프 방지
    for round_idx in range(max_tool_rounds):
        response = await asyncio.wait_for(
            loop.run_in_executor(None, _call),
            timeout=LLM_TIMEOUT,
        )

        if not getattr(response, "choices", None):
            raise ValueError("OpenAI 빈 choices")

        msg = response.choices[0].message

        # Tool 호출 요청이 없으면 최종 응답
        if not msg.tool_calls:
            content = msg.content
            if not content or not content.strip():
                raise ValueError("OpenAI 빈 content")
            logger.info(f"OpenAI 성공: {config.OPENAI_MODEL} ({len(content)}자, tool_rounds={round_idx})")
            return content

        # Tool 호출 실행
        messages.append(msg)  # assistant의 tool_call 메시지 추가

        for tool_call in msg.tool_calls:
            fn_name = tool_call.function.name
            import json as _json
            try:
                fn_args = _json.loads(tool_call.function.arguments)
            except _json.JSONDecodeError:
                fn_args = {}

            logger.info(f"Tool 호출: {fn_name}({fn_args})")

            # 실제 KIS 함수 실행
            try:
                result = await _execute_tool(fn_name, fn_args)
                result_str = _json.dumps(result, ensure_ascii=False, default=str)
            except Exception as e:
                result_str = _json.dumps({"error": str(e)}, ensure_ascii=False)
                logger.warning(f"Tool 실행 실패: {fn_name}: {e}")

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result_str,
            })

        # 다음 라운드에서 LLM이 tool 결과를 보고 계속 생성
        def _call():
            return client.chat.completions.create(
                model=config.OPENAI_MODEL,
                messages=messages,
                tools=kis_tools,
                tool_choice="auto",
            )

    raise RuntimeError(f"Tool calling {max_tool_rounds}라운드 초과")


async def _execute_tool(fn_name: str, fn_args: dict):
    """Tool 이름에 따라 실제 KIS/유틸 함수 실행."""
    from crawler.kis_api import get_current_price, get_investor_trend as kis_get_trend
    from utils.stock_resolver import resolve_stock_code as _resolve

    if fn_name == "resolve_stock_code":
        code, canonical = _resolve(fn_args.get("stock_name", ""))
        return {"stock_code": code, "canonical_name": canonical}

    elif fn_name == "get_stock_price":
        code = fn_args.get("stock_code", "")
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, get_current_price, code)

    elif fn_name == "get_investor_trend":
        code = fn_args.get("stock_code", "")
        days = fn_args.get("days", 10)
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, kis_get_trend, code, days)

    elif fn_name == "get_us_stock_price":
        from crawler.kis_api import get_us_current_price
        ticker = fn_args.get("ticker", "")
        excd = fn_args.get("exchange", "NAS")
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, get_us_current_price, ticker, excd)

    elif fn_name == "get_kr_index":
        from summarizer import kis_service
        return await kis_service.get_kr_index(fn_args.get("market", ""))

    elif fn_name == "get_us_index":
        from summarizer import kis_service
        return await kis_service.get_us_index(fn_args.get("index", ""))

    elif fn_name == "get_kr_sector_index":
        from summarizer import kis_service
        return await kis_service.get_kr_sector_index(fn_args.get("sector", ""))

    elif fn_name == "get_market_investor_flow":
        from summarizer import kis_service
        return await kis_service.get_market_investor_flow(fn_args.get("market", "KOSPI"))

    elif fn_name == "get_foreign_institution_top":
        from summarizer import kis_service
        return await kis_service.get_foreign_institution_top(
            fn_args.get("market", "KOSPI"),
            fn_args.get("top_n", 10),
        )

    elif fn_name == "get_usd_krw_rate":
        from summarizer import kis_service
        return await kis_service.get_usd_krw_rate()

    else:
        return {"error": f"알 수 없는 tool: {fn_name}"}


async def _call_gemini(
    prompt: str, image_paths: list[str] | None, system: str | None = None,
) -> str:
    client = _get_gemini()
    contents: list = [prompt]

    if image_paths:
        for path in image_paths:
            try:
                img = Image.open(path)
                img.thumbnail((MAX_IMAGE_PX, MAX_IMAGE_PX))
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=70)
                contents.append(
                    types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg")
                )
            except Exception as e:
                logger.warning(f"이미지 로드 실패 ({path}): {e}")

    def _call():
        kwargs = dict(model=config.GEMINI_MODEL, contents=contents)
        if system:
            kwargs["config"] = types.GenerateContentConfig(
                system_instruction=system,
            )
        response = client.models.generate_content(**kwargs)
        return response.text

    loop = asyncio.get_event_loop()
    result = await asyncio.wait_for(
        loop.run_in_executor(None, _call),
        timeout=LLM_TIMEOUT,
    )
    if not result or not result.strip():
        raise ValueError("Gemini 빈 응답")
    return result


async def generate(
    prompt: str,
    image_paths: list[str] | None = None,
    system: str | None = None,
) -> str:
    """OpenAI GPT-4o-mini 직행. OpenRouter 무료 체인은 실패율 90%+, 90초 낭비로 제거.

    모든 LLM 응답은 반환 전 _strip_markdown + _verify_stock_codes 필터 적용.

    OpenRouter/_call_gemini 함수는 코드에 남겨두되 generate()에서 호출하지 않음.
    향후 무료 체인 복구 필요 시 이 함수만 수정하면 됨.
    """
    if not config.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY가 .env에 설정되지 않았습니다")

    try:
        raw = await _call_openai(prompt, image_paths, system=system)
    except Exception as e:
        raise RuntimeError(f"OpenAI 호출 실패: {e}")

    if raw is None:
        raise RuntimeError("LLM 응답이 비어있습니다")

    # 마크다운 후처리 필터 (텔레그램 표시 품질 가드)
    cleaned = _strip_markdown(raw)
    if len(cleaned) != len(raw):
        logger.info(f"마크다운 필터 적용: {len(raw)} → {len(cleaned)}자")

    # 종목코드 검증 필터 (LLM 위조 차단)
    cleaned = _verify_stock_codes(cleaned)

    return cleaned
