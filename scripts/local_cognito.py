"""A tiny in-memory stand-in for Amazon Cognito, used only by scripts/local_server.py.

It speaks the same JSON protocol as the real Cognito endpoint for the four calls the
frontend makes (SignUp, ConfirmSignUp, ResendConfirmationCode, InitiateAuth), so app.js
runs unchanged locally. Instead of emailing the verification code, it prints it in the
terminal. Tokens are JWT-shaped but unsigned: local_server.py checks them by lookup,
playing the role of API Gateway's JWT authorizer. NEVER used in AWS.
"""

import base64
import json
import random
import re
import secrets
import time
import uuid

TOKEN_SECONDS = 3600
PASSWORD_RE = re.compile(r"^(?=.*[a-z])(?=.*\d).{8,}$")   # same policy as infra/cognito.tf


def _b64(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


class CognitoError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class FakeCognito:
    def __init__(self, print_code=print):
        self.users = {}          # email -> {sub, password, confirmed, code}
        self.id_tokens = {}      # token -> claims
        self.refresh_tokens = {} # token -> email
        self.print_code = print_code

    # ---------------------------------------------------------------- protocol
    def handle(self, target, body):
        """target = X-Amz-Target header. Returns (status, json body) like Cognito."""
        action = (target or "").split(".")[-1]
        handlers = {"SignUp": self.sign_up, "ConfirmSignUp": self.confirm_sign_up,
                    "ResendConfirmationCode": self.resend_code, "InitiateAuth": self.initiate_auth}
        try:
            if action not in handlers:
                raise CognitoError("InvalidParameterException", f"Unsupported action {action}")
            return 200, handlers[action](body or {})
        except CognitoError as exc:
            return 400, {"__type": exc.code, "message": exc.message}

    def verify(self, authorization):
        """Plays API Gateway's JWT authorizer: header value -> claims, or None (-> 401)."""
        token = (authorization or "").removeprefix("Bearer ").strip()
        claims = self.id_tokens.get(token)
        if not claims or claims["exp"] < time.time():
            return None
        return claims

    # ---------------------------------------------------------------- actions
    @staticmethod
    def _email(body):
        email = str(body.get("Username", "")).strip().lower()
        if "@" not in email:
            raise CognitoError("InvalidParameterException", "Username should be an email.")
        return email

    def _send_code(self, email):
        user = self.users[email]
        user["code"] = f"{random.randint(0, 999999):06d}"
        self.print_code(f"[local Cognito] verification code for {email}: {user['code']}")

    def sign_up(self, body):
        email = self._email(body)
        if email in self.users:
            raise CognitoError("UsernameExistsException", "An account with the given email already exists.")
        if not PASSWORD_RE.match(str(body.get("Password", ""))):
            raise CognitoError("InvalidPasswordException",
                               "Password must have at least 8 characters, a lowercase letter and a number.")
        self.users[email] = {"sub": str(uuid.uuid4()), "password": body["Password"], "confirmed": False}
        self._send_code(email)
        return {"UserConfirmed": False, "UserSub": self.users[email]["sub"]}

    def confirm_sign_up(self, body):
        email = self._email(body)
        user = self.users.get(email)
        if not user or str(body.get("ConfirmationCode", "")).strip() != user.get("code"):
            raise CognitoError("CodeMismatchException", "Invalid verification code provided, please try again.")
        user["confirmed"] = True
        return {}

    def resend_code(self, body):
        email = self._email(body)
        if email in self.users and not self.users[email]["confirmed"]:
            self._send_code(email)
        return {"CodeDeliveryDetails": {"DeliveryMedium": "EMAIL", "Destination": email}}

    def initiate_auth(self, body):
        flow, params = body.get("AuthFlow"), body.get("AuthParameters") or {}
        if flow == "USER_PASSWORD_AUTH":
            email = str(params.get("USERNAME", "")).strip().lower()
            user = self.users.get(email)
            if not user or user["password"] != params.get("PASSWORD"):
                raise CognitoError("NotAuthorizedException", "Incorrect username or password.")
            if not user["confirmed"]:
                raise CognitoError("UserNotConfirmedException", "User is not confirmed.")
            refresh = secrets.token_urlsafe(32)
            self.refresh_tokens[refresh] = email
            return {"AuthenticationResult": {**self._issue(email), "RefreshToken": refresh}}
        if flow == "REFRESH_TOKEN_AUTH":
            email = self.refresh_tokens.get(params.get("REFRESH_TOKEN"))
            if not email:
                raise CognitoError("NotAuthorizedException", "Invalid Refresh Token")
            return {"AuthenticationResult": self._issue(email)}
        raise CognitoError("InvalidParameterException", f"Unsupported AuthFlow {flow}")

    def _issue(self, email):
        claims = {"sub": self.users[email]["sub"], "email": email, "email_verified": True,
                  "token_use": "id", "iss": "local-cognito", "aud": "local",
                  "exp": int(time.time()) + TOKEN_SECONDS}
        token = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(claims)}.local"
        self.id_tokens[token] = claims
        return {"IdToken": token, "AccessToken": token, "ExpiresIn": TOKEN_SECONDS, "TokenType": "Bearer"}
