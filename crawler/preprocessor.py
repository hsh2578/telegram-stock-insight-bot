from utils.text_utils import is_noise


def preprocess_messages(messages: list[dict]) -> list[dict]:
    """
    노이즈 제거 후 시간순 정렬
    """
    filtered = []
    for msg in messages:
        text = msg.get("text") or ""
        has_media = msg.get("has_media", 0)

        # 텍스트도 없고 미디어도 없으면 스킵
        if not text and not has_media:
            continue

        # 텍스트가 있는데 노이즈면 스킵 (이미지만 있는 건 통과)
        if text and is_noise(text):
            continue

        filtered.append(msg)

    # 날짜(date) + 메시지ID 순 정렬
    filtered.sort(key=lambda m: (m["date"], m["message_id"]))
    return filtered
