# NBS IPS QR MCP server

Python MCP server wrapping the National Bank of Serbia **NBS IPS QR Generator /
Validator API** described in `Smernice_Generator_Validator_engl_feb2023.pdf`.

- **Installable / stdio:** `ips-gen-mcp` (default)
- **Docker / HTTP streaming:** `ips-gen-mcp --transport streamable-http`

## Install

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e .
ips-gen-mcp
```

stdio MCP client configuration:

```json
{
  "mcpServers": {
    "ips-qr": {
      "command": "ips-gen-mcp"
    }
  }
}
```

If using an installed console script, use its absolute path. The server only
writes MCP protocol messages to stdout; diagnostics go to stderr.

## Docker (streamable HTTP)

```bash
docker build -t ips-gen-mcp .
docker run --rm -p 8000:8000 ips-gen-mcp
```

The MCP endpoint is `http://localhost:8000/mcp` (streamable HTTP). Health
check: `http://localhost:8000/healthz`.

The image defaults to:

```text
MCP_TRANSPORT=streamable-http
MCP_HOST=0.0.0.0
MCP_PORT=8000
MCP_PATH=/mcp
```

There is no built-in authentication. Bind/publish it only on a trusted
network, or put it behind an authenticated reverse proxy. DNS-rebinding
protection can be enabled with `MCP_ALLOWED_HOSTS` (comma-separated, e.g.
`localhost:*,ips.example.com`) and optionally `MCP_ALLOWED_ORIGINS`.

## Tools

| Tool | NBS method | Purpose |
| --- | --- | --- |
| `build_ips_qr_text` | — | Locally build and validate the `K:PR\|V:01\|...` text. |
| `create_ips_qr` | `POST /generate` | Generate QR, return text, parsed fields, validation errors and PNG. |
| `create_ips_qr_png` | `POST /gen` | Generate only the PNG image. |
| `validate_ips_qr` | `POST /validate` | Validate raw QR text (including PT/EK point-of-sale codes). |
| `validate_ips_qr_image` | `POST /upload` | Validate a PNG/JPEG QR image supplied as base64. |

The HTTP language parameter defaults to `en`; `sr_RS` and `sr_RS_Latn` are
supported.

## Required-details feedback

Yes. Missing or invalid details are reported back to the MCP client before an
HTTP request is made. Tool errors are JSON with `missing_fields` /
`invalid_fields`, each carrying the field name, NBS tag, and explanation. An
agent can use that to ask the user only for what is missing and retry.

Required values for generation:

- `account` → tag `R`: exactly 18 digits, no dashes
- `payee` → tag `N`: up to 70 characters, at most 3 lines
- `amount` → tag `I`: `RSD`, comma decimal, e.g. `RSD3596,13`
- `payment_code` → tag `SF`: exactly 3 digits

Optional values: `payer` (`P`), `purpose` (`S`), `reference` (`RO`). Empty
optional fields are omitted, never emitted as empty tags.

For protocol-level prompts (server asks the user directly and resumes the same
tool call), MCP supports elicitation / input-required flows, but that depends
on the client. This version uses the widely supported tool-error feedback.
The input schema deliberately accepts nullable fields so the server can return
this useful missing-field list itself instead of a generic schema failure.

## Configuration

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `NBS_IPS_API_BASE_URL` | `https://nbs.rs/QRcode/api/qr/v1` | NBS API base URL. |
| `NBS_IPS_TIMEOUT` | `20` | NBS request timeout, seconds. |
| `MCP_TRANSPORT` | `stdio` | `stdio` or `streamable-http`. |
| `MCP_HOST` | `127.0.0.1` | HTTP bind address (Docker sets `0.0.0.0`). |
| `MCP_PORT` | `8000` | HTTP port. |
| `MCP_PATH` | `/mcp` | Streamable HTTP path. |
| `MCP_ALLOWED_HOSTS` | unset | Comma-separated allowed Host values. |
| `MCP_ALLOWED_ORIGINS` | unset | Comma-separated allowed Origin values. |

CLI flags `--transport`, `--host`, `--port`, and `--path` override the
corresponding environment variables.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

Unit tests use mocked HTTP and do not call the real NBS service.
