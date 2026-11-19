// Local development default (scripts/local_server.py serves the API under /api and
// a fake Cognito under /local-cognito). In AWS, Terraform uploads its own config.js
// with the real API Gateway URL and the Cognito app client id.
window.TRIPPLANNER_CONFIG = { apiBaseUrl: "/api", cognito: { endpoint: "/local-cognito", clientId: "local", local: true } };
