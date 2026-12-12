"""문서 단위 거르기 규칙 (코드 규칙이라 결과가 항상 같다 = 하네스)."""
import re

# 여러 소식을 한꺼번에 전하는 묶음 기사(뉴스레터·브리핑·라이브 블로그)
ROUNDUP_TITLE = re.compile(
    r"^(afternoon update|morning mail|first thing|the guide #|.*\bbriefing\b\s*:|morning briefing|evening briefing)"
    r"|as it happened\s*$|\blive\s*$",
    re.IGNORECASE,
)
ROUNDUP_TAG_WORDS = ("newsletter", "briefing", "afternoon-update", "morning-mail", "first-thing", "the-guide", "minutebyminute")


def is_roundup(title, tag_ids=()):
    """묶음 기사이면 True. 제목 패턴 또는 시리즈·톤 태그로 판단한다."""
    if ROUNDUP_TITLE.search(title.strip()):
        return True
    return any(w in t for t in tag_ids for w in ROUNDUP_TAG_WORDS)


def is_english(text, min_chars=80):
    """초록·본문이 영어인지 코드로 판별한다 (제목만 영어인 문서 걸러내기).
    글이 너무 짧으면 판별하지 않고 통과(True)시킨다."""
    if not text or len(text) < min_chars:
        return True
    from langdetect import DetectorFactory, detect
    DetectorFactory.seed = 0  # 결과 고정 (하네스)
    try:
        return detect(text) == "en"
    except Exception:
        return True
