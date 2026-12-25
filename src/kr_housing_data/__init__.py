"""한국 청약·공매 공공데이터 라이브러리.

- :class:`ApplyhomeClient` — 청약홈 분양정보·경쟁률·당첨 가점
- :class:`LhClient` — LH 분양·임대 공고
- :class:`OnbidClient` — 온비드 공매 물건·입찰결과
- :func:`calculate_score` — 청약 가점 계산, :func:`compare_with_winners` — 과거 당첨 가점과 비교,
  :func:`match_recent_notices` — 최근 어느 지역·단지의 당첨 가점에 닿는지
- :func:`filter_notices` — 구·동, 전용면적, 분양가로 공고 고르기
- :func:`upcoming_events` — 다가오는 접수·발표 일정, :func:`to_calendar` — 달력(.ics) 파일
"""

__version__ = "0.4.1"

from .applyhome import ApplyhomeClient  # noqa: E402
from .cache import FileCache, MemoryCache  # noqa: E402
from .conditions import NoticeFit, filter_notices  # noqa: E402
from .errors import ApiError, KrHousingError, RateLimitError, ServiceKeyError  # noqa: E402
from .export import to_dataframe, to_records  # noqa: E402
from .lh import LhClient  # noqa: E402
from .onbid import OnbidClient  # noqa: E402
from .schedule import ScheduleEvent, to_calendar, today_kst, upcoming_events  # noqa: E402
from .score import (  # noqa: E402
    CheongyakScore,
    NoticeMatch,
    NoticeSummary,
    RegionMatch,
    ScoreComparison,
    calculate_score,
    compare_with_winners,
    homeless_months,
    match_recent_notices,
    summarize_by_notice,
    summarize_by_region,
)
from .seen import SeenStore, item_key  # noqa: E402

__all__ = [
    "ApiError",
    "ApplyhomeClient",
    "CheongyakScore",
    "FileCache",
    "KrHousingError",
    "LhClient",
    "MemoryCache",
    "NoticeFit",
    "NoticeMatch",
    "NoticeSummary",
    "OnbidClient",
    "RateLimitError",
    "RegionMatch",
    "ScheduleEvent",
    "ScoreComparison",
    "SeenStore",
    "ServiceKeyError",
    "__version__",
    "calculate_score",
    "compare_with_winners",
    "filter_notices",
    "homeless_months",
    "item_key",
    "match_recent_notices",
    "summarize_by_notice",
    "summarize_by_region",
    "to_calendar",
    "to_dataframe",
    "to_records",
    "today_kst",
    "upcoming_events",
]
