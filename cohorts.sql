-- Weekly signup cohorts (Monday UTC); lag-specific eligible counts allow partial last week.
WITH lags(lag) AS (VALUES(1),(7)), eligible AS (
    SELECT p.player_id,p.signup_date,l.lag,
       date(p.signup_date, '-' || ((CAST(strftime('%w',p.signup_date) AS INTEGER)+6)%7) || ' days') AS cohort_week
    FROM players p CROSS JOIN lags l
    WHERE p.signup_date BETWEEN :start_date AND :end_date
      AND date(p.signup_date,'+' || l.lag || ' days')<=:end_date
), flags AS (
 SELECT e.*, EXISTS(SELECT 1 FROM sessions s WHERE s.player_id=e.player_id
   AND s.session_date=date(e.signup_date,'+'||e.lag||' days')) AS returned FROM eligible e
)
SELECT cohort_week, lag, COUNT(*) AS eligible_players, SUM(returned) AS returning_players,
       ROUND(100.0*SUM(returned)/COUNT(*),2) AS retention_pct
FROM flags GROUP BY cohort_week,lag ORDER BY cohort_week,lag;
