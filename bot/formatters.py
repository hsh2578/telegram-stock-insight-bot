import config


def split_message(text: str, max_len: int = config.TELEGRAM_MAX_LEN) -> list[str]:
    """4096자 초과 시 단락 기준으로 분할"""
    if len(text) <= max_len:
        return [text]

    chunks = []
    while text:
        if len(text) <= max_len:
            chunks.append(text)
            break
        # 최대 길이 내에서 마지막 줄바꿈 찾기
        cut = text.rfind("\n", 0, max_len)
        if cut == -1:
            cut = max_len
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")

    return chunks
