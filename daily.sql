-- DAU counts distinct players, not sessions; date spine includes zero-event days.
WITH RECURSIVE calendar(day) AS (
  SELECT :start_date
  UNION ALL SELECT date(day, '+1 day') FROM calendar WHERE day < :end_date
), activity AS (
  SELECT session_date AS day, COUNT(*) AS sessions, COUNT(DISTINCT player_id) AS dau,
         AVG(minutes) AS avg_session_minutes
  FROM sessions WHERE session_date BETWEEN :start_date AND :end_date GROUP BY session_date
)
SELECT calendar.day, COALESCE(dau,0) AS dau, COALESCE(sessions,0) AS sessions,
       ROUND(avg_session_minutes,1) AS avg_session_minutes,
       ROUND(CAST(sessions AS REAL)/NULLIF(dau,0),2) AS sessions_per_user
FROM calendar LEFT JOIN activity USING(day) ORDER BY calendar.day;
