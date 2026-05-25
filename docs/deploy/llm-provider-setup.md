# LLM provider setup

IRB Explorer's gateway supports five providers; pick whichever the
institution already has an enterprise relationship with. Switching is a
one-field change in the admin panel — call sites are provider-agnostic.

| Provider | Model family | Where the call goes | Auth pattern |
|---|---|---|---|
| `anthropic_direct` | Claude | `api.anthropic.com` | API key (env var) |
| `anthropic_bedrock` | Claude | AWS Bedrock | boto3 cred chain |
| `anthropic_vertex` | Claude | GCP Vertex AI | Application Default Credentials |
| `openai_direct` | GPT | `api.openai.com` | API key (env var) |
| `azure_openai` | GPT | Customer's Azure tenant | API key + deployment name |

Anthropic, Bedrock, and Vertex all serve the same Claude models — same
prompts and schemas across all three. OpenAI and Azure OpenAI serve
GPT; prompts that need provider-family adjustments live as
`*_claude.txt` / `*_openai.txt` variants under
`src/llm/prompts/`.

## Default

Out of the box, the admin panel selects:
- Provider: `anthropic_direct`
- Model: `claude-opus-4-6`

Override per the sections below.

## Anthropic direct

Env var: `ANTHROPIC_API_KEY`. Set in `.env` before `docker compose up`.
Admin panel: pick `anthropic_direct`, model `claude-opus-4-6`.

Outbound HTTPS to `api.anthropic.com` required. If the institution
blocks this, switch to Bedrock or Vertex below.

## AWS Bedrock

`AWS_REGION` in `.env` (and optionally `AWS_ACCESS_KEY_ID` /
`AWS_SECRET_ACCESS_KEY` if not using an instance profile).

Pre-deploy:
1. In AWS Bedrock console, **Model access** → enable `Anthropic
   Claude Opus 4.6` (or Sonnet, etc.) in the chosen region.
2. Confirm IAM role / user has `bedrock:InvokeModel` on the chosen
   model ARNs.

Admin panel:
- Provider: `anthropic_bedrock`
- Model: Bedrock-flavored ID, e.g.
  `anthropic.claude-opus-4-6-20250920-v1:0`

## GCP Vertex AI

`GCP_PROJECT_ID` and `GCP_REGION` in `.env` (e.g. `us-east5`). Vertex
authenticates via Application Default Credentials — mount a service
account JSON and set `GOOGLE_APPLICATION_CREDENTIALS` to its path, or
use Workload Identity if running in GKE.

Pre-deploy:
1. In Cloud Console → **Vertex AI → Model Garden**, request access to
   the Anthropic Claude models for your project.
2. Grant the service account `roles/aiplatform.user` on the project.

Admin panel:
- Provider: `anthropic_vertex`
- Model: Vertex-flavored ID, e.g. `claude-opus-4-6@20250920`

## OpenAI direct

Env var: `OPENAI_API_KEY`. Admin panel: pick `openai_direct`, model
`gpt-5` (or another OpenAI model id).

Prompts use the OpenAI-family variants automatically.

## Azure OpenAI

`AZURE_OPENAI_API_KEY` and `AZURE_OPENAI_ENDPOINT` (e.g.
`https://my-hospital.openai.azure.com/`) in `.env`.

Pre-deploy:
1. In the Azure portal, deploy the desired model under your Azure
   OpenAI resource — Azure deploys "deployment names", not model IDs.
   Note the deployment name.
2. Confirm `AZURE_OPENAI_API_VERSION` matches what your deployment
   supports (default in `.env.example` is `2024-10-21`).

Admin panel:
- Provider: `azure_openai`
- Model: the **deployment name** (e.g. `irb-gpt5-prod`), not the
  underlying model ID.

## Verifying

Easiest end-to-end check: upload a test PDF, watch
`docker compose logs -f app` — successful LLM calls write to
`llm_calls` with `provider` set, and the transcript blob lands under
the storage backend's `llm/` prefix.

If a provider is misconfigured, the gateway raises a `RuntimeError` on
the first call. Check `audit_events.event_type = 'llm.call'` rows with
`status = 'api_error'` for the underlying message.
