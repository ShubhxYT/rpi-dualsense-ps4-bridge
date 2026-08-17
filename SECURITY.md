# Security policy

## Authentication credentials

Never attach or commit `key.pem`, `serial.txt`, `sig.bin`, `ds4key.bin`, raw
authentication challenges, or complete authentication responses. Treat the
derived key block exactly like the source private key.

If credentials are accidentally published, remove them from the complete Git
history and stop using that controller identity in shared builds.

## Reporting an issue

Include software versions, service status, sanitized logs, USB state, and the
approximate time before failure. Redact controller serials, Bluetooth MAC
addresses, IP addresses, key fingerprints, challenge data, and response data.

## Network exposure

The Streamlit dashboard is designed for a trusted local network. Put it behind
authentication and TLS before exposing it beyond that network.
