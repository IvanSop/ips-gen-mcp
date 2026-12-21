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
check: `http://localhost:8000/health`.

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

## Published GHCR image

The workflow in `.github/workflows/docker-publish.yml` builds multi-architecture
images (`linux/amd64`, `linux/arm64`) and publishes them to GitHub Container
Registry:

```text
ghcr.io/ivansop/ips-gen-mcp
```

Tag rules:

| Ref | Published tags |
| --- | --- |
| Push to `main` | `edge`, `sha-<short>` |
| Push tag `v1.2.3` | `1.2.3`, `1.2`, `1`, `latest`, `sha-<short>` |
| Push tag `v0.1.0` | `0.1.0`, `0.1`, `latest`, `sha-<short>` |

`edge` moves with `main`. `latest` is published only from version tags, so it
points to the latest release. Pre-release tags such as `v1.2.3-rc.1` only get
their exact version tag.

The repository is private, so the package is normally private too. Authenticate
before pulling:

```bash
echo "$GITHUB_TOKEN" | docker login ghcr.io -u IvanSop --password-stdin
docker pull ghcr.io/ivansop/ips-gen-mcp:latest
docker run --rm -p 127.0.0.1:8000:8000 ghcr.io/ivansop/ips-gen-mcp:latest
```

The token needs `read:packages` (and `write:packages` to push manually). To allow
unauthenticated pulls, change the package visibility in GitHub package
settings if your account/repository policy permits it.

To trigger a release after committing and pushing `main`:

```bash
git tag v0.1.0
git push origin v0.1.0
```

Then check the repository's **Actions** tab for the `Publish Docker image` run.

## Tools

| Tool | NBS method | Purpose |
| --- | --- | --- |
| `build_ips_qr_text` | — | Build the `K:PR\|V:01\|...` text with minimal local checks. |
| `create_ips_qr` | `POST /generate` | Generate QR, return text, parsed fields, validation errors and PNG. |
| `validate_ips_qr` | `POST /validate` | Validate raw QR text (including PT/EK point-of-sale codes). |
| `validate_ips_qr_image` | `POST /upload` | Validate a PNG/JPEG QR image supplied as base64. |

The HTTP language parameter defaults to `en`; `sr_RS` and `sr_RS_Latn` are
supported.

The server cannot see the user's prompt, so MCP cannot infer prompt language
server-side. The server instructions tell the model to pass `lang` matching the
prompt (`en`, `sr_RS_Latn`, or `sr_RS`) for NBS validation messages and to
answer in the user's language. The model composes the final response; the
server only localizes the NBS error text it requests.

The NBS `/gen` method is not used. `/generate` already returns both the parsed
details and the base64 PNG, so it covers the same need with better validation
errors.

## Result presentation

`create_ips_qr` returns the PNG image content before the JSON details. The
server instructions and tool description also ask the model to present the
image first, followed by concise payment details, to omit the validation
status/code and service JSON from the user-facing response, and to omit the raw
payload or code block unless the user explicitly asks for it. Amounts should be
displayed with thousands separators and two decimals in the response language
(for example `RSD 3,596.13` in English or `3.596,13 RSD` in Serbian). This is
guidance to the model, not hard enforcement; the MCP client/model still
composes the final message.

## Required-details feedback

Yes. Missing required inputs are reported back to the MCP client before an HTTP
request is made. Tool errors are JSON with `missing_fields`, each carrying the
field name, NBS tag, and explanation. An agent can use that to ask the user
only for what is missing and retry.

Required values for generation (NBS validates these formats; the server only
checks that they are present):

- `account` → tag `R`: 18 digits, no dashes
- `payee` → tag `N`: up to 70 characters, at most 3 lines
- `amount` → tag `I`: `RSD` and a decimal comma, e.g. `RSD3596,13`

Optional values: `payment_code` (`SF`), `payer` (`P`), `purpose` (`S`),
`reference` (`RO`). If `payment_code` is omitted or blank, the server uses
`289` and reports `defaults_used: {"payment_code": "289"}`. The model should
mention that default in the response. Empty optional fields are omitted, never
emitted as empty tags.

## Validation boundary

Detailed format validation is delegated to NBS. Locally the server only:

- checks that required inputs are present;
- rejects `|` inside a field because it would inject or corrupt tags;
- checks image base64 and PNG/JPEG transport for `/upload`.

It does not locally enforce account length, amount syntax, payment-code digits,
name length/line count, reference syntax, or other NBS business rules. NBS
`/generate` and `/validate` responses are relayed with their `s`, `t`, `n`, and
`e` details.

## NBS service-use notes

- An NBS IPS QR code only pre-fills a payment order. The payer may change the
  data, including the amount.
- It is **not** an IPS QR code for instant payments at a merchant point of sale.
  Point-of-sale codes are generated through an acquiring bank, not the NBS IPS
  QR generator.
- Payer data (`P`) is optional. NBS recommends omitting it when the recipient
  records the paid obligation using the reference number; banks may replace or
  ignore payer data.
- When no payer data is supplied, tag `P` is omitted entirely. The server never
  emits an empty `|P:|` tag.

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
