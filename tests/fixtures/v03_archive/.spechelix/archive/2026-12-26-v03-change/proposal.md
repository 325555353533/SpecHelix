# Proposal: v03-change

## Why

Users need expiring sessions to reduce account takeover risk.

## What Changes

Reject expired session tokens at the protected endpoint.

## Alternatives Considered

Long-lived tokens were simpler but fail the security goal; refresh tokens are deferred.
