CREATE TABLE IF NOT EXISTS messages (
    channel_id   INTEGER NOT NULL,
    channel_name TEXT    NOT NULL,
    message_id   INTEGER NOT NULL,
    date         TEXT    NOT NULL,   -- 'YYYY-MM-DD' KST 기준 (기존 쿼리 호환용)
    timestamp    TEXT,                -- ISO 8601 KST 풀타임스탬프 (예: '2026-04-12T19:30:45+09:00')
    text         TEXT,
    has_media    INTEGER DEFAULT 0,
    image_path   TEXT,
    PRIMARY KEY (channel_id, message_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_channel_date ON messages(channel_id, date);
CREATE INDEX IF NOT EXISTS idx_messages_date ON messages(date);
-- idx_messages_timestamp 인덱스는 _migrate()에서 생성 (기존 DB ALTER TABLE 후)

CREATE TABLE IF NOT EXISTS summaries (
    date         TEXT PRIMARY KEY,
    summary_text TEXT NOT NULL,
    model_used   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    channel_ids  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS excluded_channels (
    channel_id   INTEGER PRIMARY KEY,
    channel_name TEXT NOT NULL,
    excluded_at  TEXT NOT NULL
);

-- 승인된 사용자 (봇 사용 허용)
CREATE TABLE IF NOT EXISTS approved_users (
    user_id      INTEGER PRIMARY KEY,
    username     TEXT,
    first_name   TEXT,
    approved_at  TEXT NOT NULL
);

-- 화이트리스트: 등록된 채널이 있으면 해당 채널만 수집
CREATE TABLE IF NOT EXISTS watched_channels (
    channel_id   INTEGER PRIMARY KEY,
    channel_name TEXT NOT NULL,
    added_at     TEXT NOT NULL
);

-- KIS 시장 스냅샷 캐시: 자동 스케줄에서 현재 시점으로 조회한 KIS 데이터를
-- 저장해두고, 과거 날짜 수동 요약 시 같은 날짜 스냅샷을 끌어다 씀.
CREATE TABLE IF NOT EXISTS market_snapshots (
    date          TEXT NOT NULL,  -- 'YYYY-MM-DD' KST
    market        TEXT NOT NULL,  -- 'KR' 또는 'US'
    snapshot_text TEXT NOT NULL,  -- 프롬프트 주입용 포매팅 블록
    raw_json      TEXT,           -- 원본 dict (재구성 대비)
    created_at    TEXT NOT NULL,
    PRIMARY KEY (date, market)
);
