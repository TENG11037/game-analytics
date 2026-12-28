PRAGMA foreign_keys = ON;
CREATE TABLE players (
    player_id INTEGER PRIMARY KEY, signup_date TEXT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('pc','console')),
    region TEXT NOT NULL
);
CREATE TABLE sessions (
    session_id INTEGER PRIMARY KEY, player_id INTEGER NOT NULL REFERENCES players(player_id),
    session_date TEXT NOT NULL, minutes INTEGER NOT NULL CHECK (minutes > 0),
    UNIQUE (player_id,session_id)
);
CREATE TABLE events (
    event_id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(session_id),
    event_minute INTEGER NOT NULL CHECK(event_minute>=0),
    event_type TEXT NOT NULL CHECK(event_type IN ('tutorial_start','tutorial_complete','raid_enter','raid_finish'))
);
CREATE TABLE raids (
    raid_id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(session_id),
    role TEXT NOT NULL CHECK(role IN ('scout','guardian','runner')),
    extracted INTEGER NOT NULL CHECK(extracted IN (0,1))
);
CREATE INDEX idx_sessions_day ON sessions(session_date, player_id);
CREATE INDEX idx_sessions_player_day ON sessions(player_id, session_date);
CREATE INDEX idx_events_type ON events(session_id, event_type);
CREATE INDEX idx_players_signup ON players(signup_date);
CREATE INDEX idx_raids_session ON raids(session_id);
CREATE TABLE dataset_meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
