// Local development default (scripts/local_server.py serves the API under /api).
// In AWS, Terraform uploads its own config.js with the real API Gateway URL.
window.TRIPPLANNER_CONFIG = { apiBaseUrl: "/api" };
