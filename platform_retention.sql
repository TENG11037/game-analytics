-- Platform-segmented D7 exact retention; report denominators to flag low sample sizes.
WITH eligible AS (
 SELECT player_id,signup_date,platform FROM players
 WHERE signup_date BETWEEN :start_date AND :end_date AND date(signup_date,'+7 days')<=:end_date
), flags AS (
 SELECT p.*, EXISTS(SELECT 1 FROM sessions s WHERE s.player_id=p.player_id
  AND s.session_date=date(p.signup_date,'+7 days')) AS returned FROM eligible p
)
SELECT platform,COUNT(*) AS eligible_players,SUM(returned) AS returning_players,
 ROUND(100.0*SUM(returned)/COUNT(*),2) AS retention_pct
FROM flags GROUP BY platform ORDER BY platform;
