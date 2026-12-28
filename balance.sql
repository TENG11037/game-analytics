-- Descriptive outcome metric, not causal balance verdict. Restrict to recorded finished raids.
SELECT r.role, COUNT(*) AS finished_raids, SUM(r.extracted) AS successful_extractions,
 ROUND(100.0*SUM(r.extracted)/COUNT(*),2) AS extraction_rate_pct,
 COUNT(DISTINCT s.player_id) AS unique_players
FROM raids r JOIN sessions s USING(session_id)
WHERE s.session_date BETWEEN :start_date AND :end_date
GROUP BY r.role ORDER BY r.role;
