# Amazon Athena – Trip Planner Analytics

## Objective
Analyze generated trip itineraries using Amazon Athena and SQL.

## AWS Services Used
- Amazon S3: Stores itinerary data.
- AWS Glue Data Catalog: Defines the database and table schemas.
- Amazon Athena: Queries and analyzes the data directly from S3.

## Dataset
Database: tripplanner_analytics
Table: itineraries

## Analysis
We executed a SQL query to compare:
- Number of itineraries generated per destination.
- Average group satisfaction score.
- Average minimum member satisfaction.

## Results

| Destination | Total itineraries | Avg. group score | Avg. min. satisfaction |
|-------------|-------------------|------------------|------------------------|
| London      | 1                 | 0.68             | 0.72                   |
| Barcelona   | 2                 | 0.63             | 0.64                   |

## Key Findings
- London achieved a higher average group score (0.68) than Barcelona (0.63).
- London also achieved higher minimum member satisfaction (0.72 vs. 0.64).
- These results are preliminary because the dataset contains only three itineraries.

## Conclusion
Amazon Athena successfully queried itinerary analytics data using SQL, without requiring a traditional database server.

The SQL query is available in `itinerary_analysis.sql`.
