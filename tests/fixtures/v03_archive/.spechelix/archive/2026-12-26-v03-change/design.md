# Design: v03-change

## Approach

Add an expiry check to session validation and return 401 for expired tokens.

## Risks

Clock skew may reject tokens slightly early; use the existing UTC clock abstraction.

## Verification Strategy

Unit and integration tests exercise valid, expired, and boundary tokens, then independent review checks spec compliance.
