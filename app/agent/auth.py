import os
import json
import urllib.request
from functools import lru_cache

import jwt
from jwt import PyJWKClient


@lru_cache(maxsize=1)
def get_jwks_client():
    region = os.environ["AWS_REGION"]
    user_pool_id = os.environ["COGNITO_USER_POOL_ID"]

    jwks_url = (
        f"https://cognito-idp.{region}.amazonaws.com/"
        f"{user_pool_id}/.well-known/jwks.json"
    )
    return PyJWKClient(jwks_url)


def verify_cognito_token(token):
    region = os.environ["AWS_REGION"]
    user_pool_id = os.environ["COGNITO_USER_POOL_ID"]
    client_id = os.environ["COGNITO_APP_CLIENT_ID"]

    issuer = (
        f"https://cognito-idp.{region}.amazonaws.com/"
        f"{user_pool_id}"
    )

    signing_key = get_jwks_client().get_signing_key_from_jwt(token)

    claims = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        issuer=issuer,
        options={
            "verify_signature": True,
            "verify_exp": True,
            "verify_iss": True,
            "verify_aud": False,
        },
    )

    if claims.get("token_use") != "access":
        raise ValueError("Invalid Cognito token type")

    if claims.get("client_id") != client_id:
        raise ValueError("Invalid Cognito app client")

    subject = claims.get("sub")
    if not subject:
        raise ValueError("Missing Cognito subject")

    return {
        "user_id": subject,
        "sub": subject,
        "verified": True,
        "identity_source": "trusted_identity_provider",
    }
