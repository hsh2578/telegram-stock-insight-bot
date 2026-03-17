import asyncio
import base64
from pathlib import Path
from openai import OpenAI
from google import genai
from google.genai import types
from PIL import Image
import io
import config
from utils.logger import logger

_openrouter: OpenAI | None = None
_gemini: genai.Client | None = None

API_TIMEOUT = 120  # 초
MAX_IMAGE_PX = 768  # 이미지 최대 크기 (메모리 절약)


def _get_openrouter() -> OpenAI:
    global _openrouter
    if _openrouter is None:
        _openrouter = OpenAI(
            base_url=config.OPENROUTER_BASE_URL,
            api_key=config.OPENROUTER_API_KEY,
            timeout=API_TIMEOUT,
        )
    return _openrouter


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

    # 이미지 없으면 텍스트 모델 실패 후 Vision 모델도 텍스트용으로 시도
    all_models = models if has_images else models + config.OPENROUTER_VISION_MODELS

    last_error = None
    for model in all_models:
        try:
            logger.info(f"OpenRouter 시도: {model}")
            def _call(m=model, msgs=messages):
                return client.chat.completions.create(model=m, messages=msgs)
            loop = asyncio.get_event_loop()
            response = await asyncio.wait_for(
                loop.run_in_executor(None, _call),
                timeout=API_TIMEOUT,
            )
            logger.info(f"OpenRouter 성공: {model}")
            return response.choices[0].message.content
        except asyncio.TimeoutError:
            logger.warning(f"OpenRouter {model} 타임아웃 ({API_TIMEOUT}초)")
            last_error = TimeoutError(f"{model} 타임아웃")
        except Exception as e:
            logger.warning(f"OpenRouter {model} 실패: {e}")
            last_error = e

    raise RuntimeError(f"OpenRouter 모든 모델 실패 ({len(all_models)}개 시도): {last_error}")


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
    return await asyncio.wait_for(
        loop.run_in_executor(None, _call),
        timeout=API_TIMEOUT,
    )


async def generate(
    prompt: str,
    image_paths: list[str] | None = None,
    system: str | None = None,
) -> str:
    """OpenRouter 우선 → 실패 시 Gemini 폴백. system: 별도 시스템 메시지"""
    try:
        return await _call_openrouter(prompt, image_paths, system=system)
    except Exception as e:
        logger.warning(f"OpenRouter 전체 실패: {e} → Gemini 폴백")

    try:
        result = await _call_gemini(prompt, image_paths, system=system)
        logger.info("Gemini 폴백 성공")
        return result
    except Exception as e:
        raise RuntimeError(f"OpenRouter, Gemini 모두 실패: {e}")
