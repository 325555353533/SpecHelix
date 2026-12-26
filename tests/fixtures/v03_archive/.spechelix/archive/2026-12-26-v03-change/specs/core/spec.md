# Delta Spec: core

## ADDED Requirements

### FR-001 Session expiry
The system MUST reject session tokens once they are expired.

#### AC-001.1 Expired token is rejected
- **Given** a session token expired one minute ago
- **When** the client calls a protected endpoint
- **Then** the response status is 401 and no protected data is returned
