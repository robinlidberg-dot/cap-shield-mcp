#!/usr/bin/env python3
"""
cap_pass_verify_referens.py — reference verifier for a CAP-Shield Pass

WHAT THIS IS: the "three lines of code that import nothing of ours"
promised in CAP-Shield_Spec_FAS-P_Passet.md, section 7, item 7. It is
NOT part of the CAP-Shield server — it imports nothing from any cap_*
module on purpose, because the whole point of the Pass (spec §2) is
that anyone can verify one without asking CAP-Shield anything except
"what are your current public keys" (GET /.well-known/jwks.json).

WHY THIS FILE EXISTS: a 2026 review of MCP deployments found that only
18% of servers that RECEIVE a bearer token actually check its audience
before trusting it (NHIMG, "How should security teams implement
audience-bound tokens for MCP servers?"). CAP-Shield already puts `aud`
and `cap_scope` in every Pass that asks for them — the gap is not in
what gets issued, it is in what most integrators bother to check on
the receiving end. This file is that missing half, written once,
correctly, so a relying party can copy it instead of getting it wrong.

WHAT "CORRECT" MEANS HERE, concretely:
  1. Signature verified against CAP-Shield's published JWKS — never
     trust the `alg` header from the token itself (classic JWT
     algorithm-confusion attack; see cap_auth.py's own docstring for
     the same warning on the issuing side).
  2. `exp` checked — PyJWT does this by default, but we say so
     explicitly because a silent default is how people get this wrong.
  3. `aud` checked against YOUR OWN identifier, not just "does an aud
     claim exist." A Pass with no audience at all is legitimately
     broader (see cap_d_pass_audience_varning.py) — it is up to YOU
     to decide whether to accept an audience-less Pass at all.
  4. `cap_scope`, if present, checked against the SPECIFIC action you
     are about to allow — not just "does a scope claim exist."

WHAT THIS FILE DELIBERATELY DOES NOT DO: it does not, and cannot,
validate `cap_acts_for` against reality. CAP-Shield does not validate
it either (spec §3) — a Pass proves "the holder of this key claimed
this, at this time, and the claim is in an audit chain," never more.
Deciding whether to trust a specific `cap_acts_for` claim is a business
decision for the relying party, not a cryptographic one this file can
make for you.

USAGE:
    from cap_pass_verify_referens import verify_pass, PassVerificationError

    try:
        claims = verify_pass(
            token=incoming_bearer_token,
            jwks_url="https://cap-shield.se/.well-known/jwks.json",
            expected_audience="supplier.example",   # your own identifier
            required_scope_key="can_read",           # optional
            required_scope_value="invoice_json",     # optional
        )
    except PassVerificationError as exc:
        reject(str(exc))

Dependencies: PyJWT[crypto] and requests. Nothing else — not even the
rest of this repository.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import requests
import jwt as _pyjwt
import jwt.algorithms as _alg


class PassVerificationError(RuntimeError):
    """A Pass failed verification. Reject the request — do not partially
    trust a claim from a Pass that failed any check below."""


# Same allow-list discipline as cap_auth.py: never derive the algorithm
# from the token itself. A Pass is always ES256 today (cap_passport.ALG),
# but a fixed, explicit list costs nothing and closes the door on
# algorithm-confusion attacks if that ever changes.
ALLOWED_ALGS = ["ES256"]

# The issuer every CAP-Shield Pass carries in `iss`. It stays the original
# address after the move to cap-shield.se, so Passes already issued keep
# verifying. The public keys are served at both addresses.
ISSUER = "https://cap-shield-robin.fly.dev"

# How long a fetched JWKS document is trusted before being re-fetched.
# CAP-Shield rotates its signing key rarely; a short cache still avoids
# a network round-trip on every single Pass you verify.
_JWKS_CACHE_SECONDS = 300
_jwks_cache: dict[str, tuple[float, dict]] = {}


def _fetch_jwks(jwks_url: str) -> dict:
    now = time.time()
    cached = _jwks_cache.get(jwks_url)
    if cached and (now - cached[0]) < _JWKS_CACHE_SECONDS:
        return cached[1]
    resp = requests.get(jwks_url, timeout=5)
    resp.raise_for_status()
    doc = resp.json()
    _jwks_cache[jwks_url] = (now, doc)
    return doc


def _public_key_for(jwks_url: str, kid: str):
    doc = _fetch_jwks(jwks_url)
    for key in doc.get("keys", []):
        if key.get("kid") == kid:
            return _alg.ECAlgorithm.from_jwk(key)
    # Key not found in the cached document — the signing key may have
    # rotated since we last fetched. Force one re-fetch before giving up,
    # rather than caching a false negative for _JWKS_CACHE_SECONDS.
    _jwks_cache.pop(jwks_url, None)
    doc = _fetch_jwks(jwks_url)
    for key in doc.get("keys", []):
        if key.get("kid") == kid:
            return _alg.ECAlgorithm.from_jwk(key)
    raise PassVerificationError(
        f"no key with kid={kid!r} in {jwks_url} — token may be forged, "
        "or the signing key rotated out entirely (Pass is older than the "
        "issuer's key-retention window)."
    )


@dataclass
class VerifiedPass:
    claims: dict
    acts_for: str
    scope: dict | None
    # The one claim CAP-Shield checked: the key holder controlled
    # `domain` via a DNS TXT record at `verified_at`. None if absent.
    verification: dict | None = None


def verify_pass(
    *,
    token: str,
    jwks_url: str,
    expected_audience: str | None,
    required_scope_key: str | None = None,
    required_scope_value=None,
    expected_issuer: str = ISSUER,
    require_verified_domain: str | None = None,
) -> VerifiedPass:
    """Verify a CAP-Shield Pass. Raises PassVerificationError on any
    failure — signature, expiry, audience, or scope. Returns the
    verified claims only when every check that applies has passed.

    expected_audience: pass YOUR OWN identifier (whatever you gave the
    issuer as `audience` when the Pass was requested, or whatever you
    expect it to be). Pass None only if you have decided, deliberately,
    to accept audience-less Passes — see cap_d_pass_audience_varning.py
    for why that is a broader trust decision than it looks.
    """
    if not token or not isinstance(token, str):
        raise PassVerificationError("empty or malformed token")

    try:
        header = _pyjwt.get_unverified_header(token)
    except Exception as exc:
        raise PassVerificationError(f"malformed token header: {exc}") from exc

    kid = header.get("kid")
    if not kid:
        raise PassVerificationError("token header has no 'kid' — cannot "
                                     "look up a signing key, reject it")

    public_key = _public_key_for(jwks_url, kid)

    decode_kwargs: dict = {
        "algorithms": ALLOWED_ALGS,   # never read alg from the token
        "issuer": expected_issuer,
        "options": {
            "verify_signature": True,
            "verify_exp": True,
            "verify_iss": True,
            "require": ["exp", "iss", "sub", "cap_acts_for"],
        },
    }
    if expected_audience is not None:
        decode_kwargs["audience"] = expected_audience
        decode_kwargs["options"]["verify_aud"] = True
    else:
        decode_kwargs["options"]["verify_aud"] = False

    try:
        claims = _pyjwt.decode(token, key=public_key, **decode_kwargs)
    except _pyjwt.ExpiredSignatureError as exc:
        raise PassVerificationError("Pass expired") from exc
    except _pyjwt.InvalidIssuerError as exc:
        raise PassVerificationError(
            f"Pass issuer is not {expected_issuer!r} — not a CAP-Shield Pass"
        ) from exc
    except _pyjwt.InvalidAudienceError as exc:
        raise PassVerificationError(
            f"Pass audience does not match {expected_audience!r} — this "
            "Pass was not issued for you, even though the signature is "
            "genuine"
        ) from exc
    except Exception as exc:
        raise PassVerificationError(f"Pass rejected: {type(exc).__name__}: {exc}") from exc

    scope = claims.get("cap_scope")
    if required_scope_key is not None:
        if scope is None:
            raise PassVerificationError(
                "this Pass carries no cap_scope claim at all, but you "
                f"require {required_scope_key!r} — treat an unscoped "
                "Pass as broader authority, not as implicit permission"
            )
        if scope.get(required_scope_key) != required_scope_value:
            raise PassVerificationError(
                f"cap_scope[{required_scope_key!r}] = "
                f"{scope.get(required_scope_key)!r}, required "
                f"{required_scope_value!r} — the Pass does not claim "
                "authority for this specific action"
            )

    verification = claims.get("cap_verification")
    if require_verified_domain is not None:
        domain = (verification or {}).get("domain")
        if domain != require_verified_domain.strip().lower().rstrip("."):
            raise PassVerificationError(
                f"Pass carries no verified domain {require_verified_domain!r}"
                + (f" (it has {domain!r})" if domain else "")
                + " — the owner has not proven control of it")

    return VerifiedPass(
        claims=claims,
        acts_for=claims["cap_acts_for"],
        scope=scope,
        verification=verification,
    )


if __name__ == "__main__":
    # Self-test against a locally issued Pass — proves this file verifies
    # correctly without importing cap_passport for anything except
    # producing a token to test against (the test setup, not the check).
    import tempfile

    print("This is a reference verifier, meant to run at the RELYING "
          "PARTY, not at CAP-Shield. Running a local self-test only:\n")

    try:
        from cap_passport import PassportIssuer  # test fixture only
    except ImportError:
        raise SystemExit("Self-test needs cap_passport.py from the CAP-Shield "
                         "server, which you do not need to verify Passes. "
                         "Import verify_pass from this file and use it.")

    with tempfile.TemporaryDirectory() as tmp:
        issuer = PassportIssuer(key_dir=tmp)
        good = issuer.issue(
            issuer_url="https://cap-shield-robin.fly.dev",
            tenant_key="tenant-abc",
            acts_for="acme-corp/procurement",
            audience="supplier.example",
            scope={"can_read": "invoice_json"},
        )

        # Monkeypatch the JWKS fetch so the self-test needs no network.
        _jwks_cache["https://cap-shield-robin.fly.dev/.well-known/jwks.json"] = (
            time.time(), issuer.jwks()
        )

        ok = verify_pass(
            token=good["jwt"],
            jwks_url="https://cap-shield-robin.fly.dev/.well-known/jwks.json",
            expected_audience="supplier.example",
            required_scope_key="can_read",
            required_scope_value="invoice_json",
        )
        assert ok.acts_for == "acme-corp/procurement"
        print("[OK] correctly-addressed, correctly-scoped Pass accepted")

        try:
            verify_pass(
                token=good["jwt"],
                jwks_url="https://cap-shield-robin.fly.dev/.well-known/jwks.json",
                expected_audience="someone-else.example",
            )
            raise AssertionError("wrong-audience Pass was accepted!")
        except PassVerificationError:
            print("[OK] Pass addressed to a different audience is rejected")

        try:
            verify_pass(
                token=good["jwt"],
                jwks_url="https://cap-shield-robin.fly.dev/.well-known/jwks.json",
                expected_audience="supplier.example",
                required_scope_key="can_write",
                required_scope_value="invoice_json",
            )
            raise AssertionError("out-of-scope action was accepted!")
        except PassVerificationError:
            print("[OK] action outside cap_scope is rejected")

        print("\nALL GREEN — reference verifier behaves as documented.")
