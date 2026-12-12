-- 사람이 고른 하위 주제 (5 결정)
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  result_source TEXT NOT NULL,      -- 어떤 토픽 결과를 보고 골랐는지 (runs/<토픽ID> 또는 가짜 결과)
  option_kind TEXT NOT NULL,        -- rising | academic_lead | fading
  option_title TEXT NOT NULL,
  topic INTEGER NOT NULL,
  topic_name TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT ''
);

-- 고른 하위 주제의 대표 문서 읽기 체크리스트 (6 실행 확인)
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  decision_id INTEGER NOT NULL REFERENCES decisions(id),
  position INTEGER NOT NULL,
  doc_id TEXT,
  text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT
);
