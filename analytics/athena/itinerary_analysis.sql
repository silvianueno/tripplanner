-- Analyze itinerary scores by destination using AWS Athena

SELECT
    destination,
    COUNT(*) AS total_itineraries,
    ROUND(AVG(group_score), 2) AS avg_group_score,
    ROUND(AVG(min_member_satisfaction), 2) AS avg_min_satisfaction
FROM tripplanner_analytics.itineraries
GROUP BY destination
ORDER BY avg_group_score DESC;
