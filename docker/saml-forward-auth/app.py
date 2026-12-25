#!/usr/bin/env python3
"""SAML 2.0 Forward-Auth Bridge for Casdoor IdP and Reverse Proxies (Traefik/Caddy).

Validates user sessions for reverse-proxy forwardAuth, initiates SAML AuthnRequests,
processes SAML Responses from Casdoor (https://auth.sharmasecure.net), and serves
SAML SP XML metadata.
"""

import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.parse
import uuid
import zlib
from datetime import datetime, timezone
import defusedxml.ElementTree as ET
from flask import Flask, make_response, redirect, render_template_string, request

app = Flask(__name__)

# Configuration
AUTH_PORT = int(os.environ.get("AUTH_PORT", "9000"))
CASDOOR_SAML_ENDPOINT = os.environ.get(
    "CASDOOR_SAML_ENDPOINT", "https://auth.sharmasecure.net/api/acs"
)
SAML_ENTITY_ID = os.environ.get("SAML_ENTITY_ID", "urn:mms:server:saml")
SAML_ACS_URL = os.environ.get(
    "SAML_ACS_URL", "https://auth.example.com/saml/acs"
)
COOKIE_NAME = os.environ.get("COOKIE_NAME", "_mms_saml_session")
COOKIE_SECRET = os.environ.get(
    "COOKIE_SECRET", "change-this-to-a-secure-random-secret-key-in-production"
).encode("utf-8")
COOKIE_DOMAIN = os.environ.get("COOKIE_DOMAIN", "")
SESSION_LIFETIME = int(os.environ.get("SESSION_LIFETIME_SECONDS", "86400"))

# XML Namespaces
SAML_NS = {
    "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
    "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
    "md": "urn:oasis:names:tc:SAML:2.0:metadata",
}


def sign_data(data_bytes: bytes) -> str:
    """Generate HMAC-SHA256 signature for session payload."""
    return hmac.new(COOKIE_SECRET, data_bytes, hashlib.sha256).hexdigest()


def create_session_cookie(user_data: dict) -> str:
    """Create a signed JSON session token."""
    payload = {
        "data": user_data,
        "exp": int(time.time()) + SESSION_LIFETIME,
        "nonce": uuid.uuid4().hex,
    }
    raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = sign_data(raw_json)
    encoded_payload = base64.urlsafe_b64encode(raw_json).decode("utf-8")
    return f"{encoded_payload}.{signature}"


def verify_session_cookie(cookie_val: str):
    """Verify and unpack a signed session cookie. Returns user_data dict or None."""
    if not cookie_val or "." not in cookie_val:
        return None
    try:
        encoded_payload, sig = cookie_val.split(".", 1)
        raw_json = base64.urlsafe_b64decode(encoded_payload.encode("utf-8"))
        expected_sig = sign_data(raw_json)
        if not hmac.compare_digest(sig, expected_sig):
            return None
        payload = json.loads(raw_json.decode("utf-8"))
        if payload.get("exp", 0) < time.time():
            return None
        return payload.get("data")
    except Exception:
        return None


@app.route("/healthz", methods=["GET"])
def healthz():
    return {"status": "ok", "service": "saml-forward-auth"}, 200


@app.route("/verify", methods=["GET", "HEAD"])
@app.route("/auth", methods=["GET", "HEAD"])
def verify():
    """ForwardAuth verification endpoint called by Traefik/Caddy.

    Returns HTTP 200 with X-Auth-* headers on success, or HTTP 401 / 302 redirect.
    """
    cookie_val = request.cookies.get(COOKIE_NAME)
    user = verify_session_cookie(cookie_val)

    if user:
        resp = make_response("", 200)
        resp.headers["X-Auth-User"] = user.get("username", "anonymous")
        resp.headers["X-Auth-Email"] = user.get("email", "")
        resp.headers["X-Auth-Name"] = user.get("display_name", "")
        resp.headers["X-Auth-Groups"] = ",".join(user.get("groups", []))
        return resp

    # Determine original client URL from reverse proxy headers
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "https")
    forwarded_host = request.headers.get("X-Forwarded-Host", request.host)
    forwarded_uri = request.headers.get("X-Forwarded-Uri", "/")
    orig_url = f"{forwarded_proto}://{forwarded_host}{forwarded_uri}"

    # If non-GET request or explicitly requesting JSON, return 401 Unauthorized
    if request.method != "GET" or "application/json" in request.headers.get("Accept", ""):
        return make_response({"error": "Unauthorized", "login_url": f"/saml/login?rd={urllib.parse.quote(orig_url)}"}, 401)

    # Redirect browser to SAML login endpoint
    login_url = f"/saml/login?rd={urllib.parse.quote(orig_url)}"
    return redirect(login_url, code=302)


@app.route("/saml/login", methods=["GET"])
def saml_login():
    """Builds SAML AuthnRequest and redirects user to Casdoor SingleSignOnService."""
    relay_state = request.args.get("rd", "/")
    request_id = "_" + uuid.uuid4().hex
    issue_instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    authn_request = f"""<samlp:AuthnRequest xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
    xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    ID="{request_id}"
    Version="2.0"
    IssueInstant="{issue_instant}"
    Destination="{CASDOOR_SAML_ENDPOINT}"
    AssertionConsumerServiceURL="{SAML_ACS_URL}"
    ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">
    <saml:Issuer>{SAML_ENTITY_ID}</saml:Issuer>
    <samlp:NameIDPolicy Format="urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified" AllowCreate="true"/>
</samlp:AuthnRequest>"""

    # Deflate and base64-encode for HTTP-Redirect binding
    deflated = zlib.compress(authn_request.encode("utf-8"))[2:-4]
    encoded_req = base64.b64encode(deflated).decode("utf-8")

    params = {
        "SAMLRequest": encoded_req,
        "RelayState": relay_state,
    }
    redirect_url = f"{CASDOOR_SAML_ENDPOINT}?{urllib.parse.urlencode(params)}"
    return redirect(redirect_url, code=302)


@app.route("/saml/acs", methods=["POST"])
def saml_acs():
    """Assertion Consumer Service endpoint. Receives POSTed SAMLResponse from Casdoor."""
    saml_response_b64 = request.form.get("SAMLResponse")
    relay_state = request.form.get("RelayState", "/")

    if not saml_response_b64:
        return make_response({"error": "Missing SAMLResponse"}, 400)

    try:
        xml_bytes = base64.b64decode(saml_response_b64)
        root = ET.fromstring(xml_bytes)

        # Check status code
        status_el = root.find(".//samlp:StatusCode", SAML_NS)
        if status_el is not None:
            status_val = status_el.attrib.get("Value", "")
            if "Success" not in status_val:
                return make_response({"error": f"SAML Authentication Failed: {status_val}"}, 403)

        # Extract NameID (Username / Subject)
        name_id_el = root.find(".//saml:Subject/saml:NameID", SAML_NS)
        username = name_id_el.text.strip() if (name_id_el is not None and name_id_el.text) else "user"

        # Extract Attributes
        attributes = {}
        for attr in root.findall(".//saml:AttributeStatement/saml:Attribute", SAML_NS):
            name = attr.attrib.get("Name", "")
            vals = [val.text.strip() for val in attr.findall("saml:AttributeValue", SAML_NS) if val.text]
            if name:
                attributes[name] = vals[0] if len(vals) == 1 else vals

        email = attributes.get("email") or attributes.get("mail") or f"{username}@sharmasecure.net"
        display_name = attributes.get("displayName") or attributes.get("name") or username
        groups = attributes.get("groups") or attributes.get("roles") or ["users"]
        if isinstance(groups, str):
            groups = [groups]

        user_data = {
            "username": username,
            "email": email,
            "display_name": display_name,
            "groups": groups,
        }

        # Create secure session cookie
        cookie_val = create_session_cookie(user_data)
        safe_redirect = relay_state if relay_state.startswith("http") or relay_state.startswith("/") else "/"

        resp = redirect(safe_redirect, code=302)
        resp.set_cookie(
            COOKIE_NAME,
            cookie_val,
            max_age=SESSION_LIFETIME,
            httponly=True,
            secure=True,
            samesite="Lax",
            domain=COOKIE_DOMAIN if COOKIE_DOMAIN else None,
            path="/",
        )
        return resp

    except Exception as exc:
        return make_response({"error": "Invalid SAML Assertion", "details": str(exc)}, 400)


@app.route("/saml/metadata", methods=["GET"])
def saml_metadata():
    """Exposes SAML 2.0 Service Provider Metadata XML for Casdoor configuration."""
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata"
    entityID="{SAML_ENTITY_ID}">
    <md:SPSSODescriptor AuthnRequestsSigned="false" WantAssertionsSigned="true"
        protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
        <md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified</md:NameIDFormat>
        <md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
            Location="{SAML_ACS_URL}" index="0" isDefault="true"/>
    </md:SPSSODescriptor>
</md:EntityDescriptor>"""
    resp = make_response(xml, 200)
    resp.headers["Content-Type"] = "application/xml; charset=utf-8"
    return resp


@app.route("/saml/logout", methods=["GET", "POST"])
def saml_logout():
    """Logs user out by clearing session cookie."""
    resp = redirect("/", code=302)
    resp.delete_cookie(
        COOKIE_NAME,
        domain=COOKIE_DOMAIN if COOKIE_DOMAIN else None,
        path="/",
    )
    return resp


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=AUTH_PORT)
