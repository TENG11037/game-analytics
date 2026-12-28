-- Day-0 funnel, non-decreasing event-minute sequence within the same session. Counts unique players at each stage.
WITH new_players AS (
 SELECT player_id,signup_date FROM players WHERE signup_date BETWEEN :start_date AND :end_date
), day0_sessions AS (
 SELECT s.session_id,s.player_id FROM sessions s JOIN new_players p ON p.player_id=s.player_id
 WHERE s.session_date=p.signup_date
), progress AS (
 SELECT s.*,
 EXISTS(SELECT 1 FROM events a WHERE a.session_id=s.session_id AND a.event_type='tutorial_start') AS started,
 EXISTS(SELECT 1 FROM events a JOIN events b ON b.session_id=a.session_id AND b.event_type='tutorial_complete'
   AND b.event_minute>=a.event_minute WHERE a.session_id=s.session_id AND a.event_type='tutorial_start') AS completed,
 EXISTS(SELECT 1 FROM events a JOIN events b ON b.session_id=a.session_id AND b.event_type='tutorial_complete' AND b.event_minute>=a.event_minute
   JOIN events c ON c.session_id=b.session_id AND c.event_type='raid_enter' AND c.event_minute>=b.event_minute
   WHERE a.session_id=s.session_id AND a.event_type='tutorial_start') AS entered
 FROM day0_sessions s
), counts AS (
 SELECT 1 AS ord,'Signup' AS stage,COUNT(*) AS players FROM new_players
 UNION ALL SELECT 2,'Session started',COUNT(DISTINCT player_id) FROM day0_sessions
 UNION ALL SELECT 3,'Tutorial started',COUNT(DISTINCT player_id) FROM progress WHERE started
 UNION ALL SELECT 4,'Tutorial completed',COUNT(DISTINCT player_id) FROM progress WHERE completed
 UNION ALL SELECT 5,'First raid entered',COUNT(DISTINCT player_id) FROM progress WHERE entered
)
SELECT stage,players,ROUND(100.0*players/NULLIF((SELECT COUNT(*) FROM new_players),0),2) AS signup_conversion_pct
FROM counts ORDER BY ord;
