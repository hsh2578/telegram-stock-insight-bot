import re
import unicodedata

AD_PATTERNS = [
    # 리딩방/유료 서비스 홍보
    r"리딩방",
    r"VIP\s*(초대|가입|채널|회원)",
    r"프리미엄\s*(채널|서비스|구독)",
    r"유료\s*(회원|서비스|픽)",
    # 수익 과장
    r"수익률\s*\d+%\s*보장",
    r"\d+%\s*수익\s*보장",
    r"단기\s*\d+%",
    r"수익\s*인증",
    # 무료 신호/픽
    r"무료\s*(신호|픽|종목|추천|입장)",
    r"공짜\s*(신호|픽|정보)",
    # 채널/오픈채팅 유입
    r"텔레그램\s*입장",
    r"카카오톡\s*오픈",
    r"오픈채팅",
    r"t\.me/",
    r"@\w+\s*(로|으로)\s*(오세요|초대|들어오세요)",
    # 구독/좋아요 유도
    r"구독\s*(부탁|눌러|해주세요)",
    r"좋아요\s*(눌러|부탁)",
    r"알림\s*설정",
    # 광고성 모집
    r"회원\s*(모집|선착순)",
    r"선착순\s*\d+명",
    r"지금\s*바로\s*(입장|가입|신청)",
]

_AD_RE = re.compile("|".join(AD_PATTERNS), re.IGNORECASE)


def is_emoji_only(text: str) -> bool:
    """이모지, 공백만으로 구성된 텍스트인지 확인"""
    cleaned = text.strip()
    for char in cleaned:
        cat = unicodedata.category(char)
        if cat.startswith("L") or cat.startswith("N"):
            return False
    return True


def is_noise(text: str | None) -> bool:
    """노이즈 메시지 여부 (필터링 대상이면 True)"""
    if not text:
        return True
    stripped = text.strip()
    if len(stripped) < 10:
        return True
    if is_emoji_only(stripped):
        return True
    if _AD_RE.search(stripped):
        return True
    return False


def truncate(text: str, max_chars: int) -> str:
    """최대 글자수 초과 시 앞부분 자름 (최신 메시지 우선 유지)"""
    if len(text) <= max_chars:
        return text
    return "...(앞부분 생략)...\n" + text[-max_chars:]
