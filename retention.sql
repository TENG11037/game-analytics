-- Exact calendar day retention, not rolling retention. Exclude ineligible cohort dates separately by lag.
WITH lags(lag) AS (VALUES (1),(7)), eligible AS (
    SELECT p.player_id,p.signup_date,l.lag
    FROM players p CROSS JOIN lags l
    WHERE p.signup_date BETWEEN :start_date AND :end_date
      AND date(p.signup_date, '+' || l.lag || ' days') <= :end_date
), flags AS (
    SELECT e.*, EXISTS(SELECT 1 FROM sessions s WHERE s.player_id=e.player_id
       AND s.session_date=date(e.signup_date,'+' || e.lag || ' days')) AS returned
    FROM eligible e
)
SELECT lag,COUNT(*) AS eligible_players,SUM(returned) AS returning_players,
       ROUND(100.0*SUM(returned)/COUNT(*),2) AS retention_pct
FROM flags GROUP BY lag ORDER BY lag;
