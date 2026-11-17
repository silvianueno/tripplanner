"""The fake Cognito of local mode behaves like the real one for the calls app.js makes."""

from scripts.local_cognito import FakeCognito

T = "AWSCognitoIdentityProviderService."


def make():
    codes = []
    return FakeCognito(print_code=codes.append), codes


def test_sign_up_confirm_sign_in_and_verify():
    cognito, codes = make()
    status, res = cognito.handle(T + "SignUp", {"Username": "Anna@Example.com", "Password": "viatge2026"})
    assert status == 200 and res["UserConfirmed"] is False
    code = codes[-1].split(": ")[-1]

    # cannot sign in before verifying the email
    status, err = cognito.handle(T + "InitiateAuth", {"AuthFlow": "USER_PASSWORD_AUTH",
                                                      "AuthParameters": {"USERNAME": "anna@example.com", "PASSWORD": "viatge2026"}})
    assert status == 400 and err["__type"] == "UserNotConfirmedException"

    assert cognito.handle(T + "ConfirmSignUp", {"Username": "anna@example.com", "ConfirmationCode": "000000x"})[0] == 400
    assert cognito.handle(T + "ConfirmSignUp", {"Username": "anna@example.com", "ConfirmationCode": code})[0] == 200

    status, res = cognito.handle(T + "InitiateAuth", {"AuthFlow": "USER_PASSWORD_AUTH",
                                                      "AuthParameters": {"USERNAME": "anna@example.com", "PASSWORD": "viatge2026"}})
    assert status == 200
    tokens = res["AuthenticationResult"]
    claims = cognito.verify(f"Bearer {tokens['IdToken']}")
    assert claims["email"] == "anna@example.com" and claims["sub"]

    # refresh gives a new valid token for the same user
    status, res = cognito.handle(T + "InitiateAuth", {"AuthFlow": "REFRESH_TOKEN_AUTH",
                                                      "AuthParameters": {"REFRESH_TOKEN": tokens["RefreshToken"]}})
    assert status == 200 and cognito.verify("Bearer " + res["AuthenticationResult"]["IdToken"])["sub"] == claims["sub"]


def test_rejections():
    cognito, _ = make()
    assert cognito.verify(None) is None
    assert cognito.verify("Bearer made-up-token") is None
    assert cognito.handle(T + "SignUp", {"Username": "a@b.c", "Password": "short1"})[1]["__type"] == "InvalidPasswordException"
    assert cognito.handle(T + "SignUp", {"Username": "a@b.c", "Password": "longenough1"})[0] == 200
    assert cognito.handle(T + "SignUp", {"Username": "A@B.C", "Password": "longenough1"})[1]["__type"] == "UsernameExistsException"
    status, err = cognito.handle(T + "InitiateAuth", {"AuthFlow": "USER_PASSWORD_AUTH",
                                                      "AuthParameters": {"USERNAME": "a@b.c", "PASSWORD": "wrong"}})
    assert status == 400 and err["__type"] == "NotAuthorizedException"
