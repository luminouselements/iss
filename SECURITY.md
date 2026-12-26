# Security

## Scope

This project retrieves public ISS position data and sends concise messages to a
Meshtastic node over TCP. It has no authentication credentials for the public
position API.

## Reporting a vulnerability

Do not publish exploit details or sensitive deployment information in a public
issue. Use GitHub's **Report a vulnerability** feature for this repository if
private vulnerability reporting is enabled. Otherwise, contact the repository
maintainer privately before sharing details publicly.

Include the affected file or version, impact, and concise reproduction steps.
Remove `.env` contents, node addresses, private channel settings, and other
sensitive data from logs and reports.

## Operational security

- Keep `.env`, `iss_state.json`, virtual environments, and logs out of version
  control.
- The script only accepts HTTPS API URLs and rejects URLs containing
  credentials.
- The Meshtastic TCP interface is plaintext and unauthenticated. Restrict it
  to trusted hosts and networks; do not expose it to the public internet.
- Run the script with the least filesystem and network permissions needed.
- Configure `ISS_STATE_FILE` in a directory writable only by the account that
  runs the script.
- Keep Python and dependencies in `requirements.txt` current. Review
  dependency changes before deployment.
- Treat API response data as external input. The script validates required
  numeric fields and rejects non-finite values.
- Review logs before sharing them because they can reveal node addresses,
  target coordinates, local paths, and exception details.
