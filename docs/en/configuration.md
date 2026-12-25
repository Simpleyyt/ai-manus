# 📋 Configuration Guide

## Configuration Items

### Model Provider Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `API_KEY` | - | Yes | API key for the LLM model |
| `API_BASE` | `http://mockserver:8090/v1` | No | Base API address for specifying model service endpoint |

### Model Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `MODEL_PROVIDER` | `openai` | No | Model provider that selects the underlying LLM integration (e.g. `openai`, `deepseek`, `anthropic`, `ollama`, `orcarouter`, `nodecode`, `atlara`, `martllm`); only used when `LLM_PROVIDER=langchain` |
| `MODEL_NAME` | `deepseek-chat` | Yes | Name of the model to use |
| `TEMPERATURE` | `0.7` | No | Randomness level of model responses, range 0-1 |
| `MAX_TOKENS` | `2000` | No | Maximum number of tokens in model response |
| `LLM_PROVIDER` | `langchain` | No | LLM gateway implementation: `langchain` (default, many providers via `init_chat_model`) or `openai` (direct OpenAI Python SDK for OpenAI / compatible endpoints) |
| `EXTRA_HEADERS` | - | No | Extra HTTP headers for model requests, as a JSON object string (e.g. `{"X-Api-Key":"xxx"}`); required by some gateways |

### Configuring Different Models / Providers

The backend calls the LLM through **LangChain's [`init_chat_model`](https://python.langchain.com/api_reference/langchain/chat_models/langchain.chat_models.base.init_chat_model.html)**, so you can **switch model providers entirely via environment variables — no code changes required**: `MODEL_PROVIDER` selects the integration, `MODEL_NAME` picks the specific model, `API_KEY` / `API_BASE` supply the credentials and endpoint, and `EXTRA_HEADERS` can add custom request headers.

The following providers are built in (their LangChain integration packages are pre-installed in `backend/pyproject.toml`):

| `MODEL_PROVIDER` | Description | Integration package |
|------------------|-------------|----------------------|
| `openai` | OpenAI and **any OpenAI-compatible endpoint** (DeepSeek, Moonshot, Qwen, vLLM, OneAPI, local gateways, …), pointed at via `API_BASE` | `langchain-openai` |
| `deepseek` | Native DeepSeek integration | `langchain-deepseek` |
| `anthropic` | Anthropic Claude | `langchain-anthropic` |
| `ollama` | Open-source models served locally by Ollama | `langchain-ollama` |
| `orcarouter` | OrcaRouter gateway (OpenAI-compatible, exposes a `provider/model` model namespace); defaults to `https://api.orcarouter.ai/v1`, overridable via `API_BASE` | `langchain-openai` |
| `nodecode` | [Nodecode](https://nodecode.ai/docs/cyber) Cyber v1 API (OpenAI-compatible); defaults to `https://api.nodecode.ai/v1`, overridable via `API_BASE` | `langchain-openai` |
| `atlara` | [Atlara](https://atlara.ai) local-first API (OpenAI-compatible; one key for open models and Claude, GPT and Gemini); defaults to `https://api.atlara.ai/v1`, overridable via `API_BASE`; keys at https://cloud.atlara.ai | `langchain-openai` |
| `martllm` | [MartLLM](https://martllm.com) API (OpenAI-compatible; one key for chat models from DeepSeek, Qwen, Kimi, GLM, Claude, Gemini and more, with `maker/model` ids listed at `https://api.martllm.com/v1/models`); defaults to `https://api.martllm.com/v1`, overridable via `API_BASE`; keys at https://martllm.com/signup?ref=agent:ai-manus&next=/dashboard/keys | `langchain-openai` |

**Examples:**

- **OpenAI**
  ```env
  MODEL_PROVIDER=openai
  MODEL_NAME=gpt-4o
  API_KEY=sk-...
  # API_BASE can be omitted to use the official default endpoint
  ```

- **OpenAI-compatible endpoint** (DeepSeek official API / OneAPI / vLLM, the most common setup)
  ```env
  MODEL_PROVIDER=openai
  MODEL_NAME=deepseek-chat
  API_BASE=https://api.deepseek.com/v1
  API_KEY=sk-...
  ```

- **DeepSeek native integration**
  ```env
  MODEL_PROVIDER=deepseek
  MODEL_NAME=deepseek-chat
  API_KEY=sk-...
  ```

- **Anthropic Claude**
  ```env
  MODEL_PROVIDER=anthropic
  MODEL_NAME=claude-3-5-sonnet-latest
  API_KEY=sk-ant-...
  ```

- **Ollama (local)**
  ```env
  MODEL_PROVIDER=ollama
  MODEL_NAME=llama3.1
  API_BASE=http://host.docker.internal:11434
  API_KEY=ollama   # Ollama needs no real key, but API_KEY must be non-empty to pass validation
  ```

- **OrcaRouter**
  ```env
  MODEL_PROVIDER=orcarouter
  MODEL_NAME=anthropic/claude-sonnet-4.5
  API_KEY=sk-orcarouter-...
  # API_BASE can be omitted to use the default https://api.orcarouter.ai/v1; set it to override for a self-hosted gateway
  ```

- **Nodecode**
  ```env
  MODEL_PROVIDER=nodecode
  MODEL_NAME=nodecode-cyber-v1
  API_KEY=sk-nc-...
  # API_BASE can be omitted to use the default https://api.nodecode.ai/v1; set it to override
  ```

- **Atlara**
  ```env
  MODEL_PROVIDER=atlara
  MODEL_NAME=DeepSeek-V4.1-Flash
  API_KEY=...
  # API_BASE can be omitted to use the default https://api.atlara.ai/v1; model IDs are case-sensitive
  ```

- **MartLLM**
  ```env
  MODEL_PROVIDER=martllm
  MODEL_NAME=deepseek/deepseek-v4.1-flash
  API_KEY=mart_...
  # API_BASE can be omitted to use the default https://api.martllm.com/v1; model IDs take the maker/model form
  ```

> **Adding more providers**: `init_chat_model` also supports Google Gemini, AWS Bedrock, Azure OpenAI, Mistral and many more. Just add the matching `langchain-xxx` integration package (e.g. `langchain-google-genai`) to `backend/pyproject.toml`, rebuild the images (`./build.sh` or `./dev.sh build`), and set `MODEL_PROVIDER` accordingly. See the [LangChain `init_chat_model` docs](https://python.langchain.com/api_reference/langchain/chat_models/langchain.chat_models.base.init_chat_model.html) for the full list of providers and names.

### Switching the LLM Gateway Provider (`LLM_PROVIDER`)

The backend calls the LLM through a single domain `LLM` interface, whose concrete implementation is chosen by `LLM_PROVIDER`:

| `LLM_PROVIDER` | Description | When to use |
|---------------|-------------|-------------|
| `langchain` (default) | Calls via LangChain `init_chat_model`; combined with `MODEL_PROVIDER` it supports OpenAI, DeepSeek, Anthropic, Ollama and more | When you need multiple providers or the LangChain ecosystem (JSON repair, retries, …) |
| `openai` | Uses the official `openai` Python SDK directly to call OpenAI and **any OpenAI-compatible endpoint** (via `API_BASE`), without going through LangChain | When you only use OpenAI / compatible endpoints and want fewer dependencies / native SDK behavior |

- Both implementations consume the same settings (`MODEL_NAME`, `API_KEY`, `API_BASE`, `TEMPERATURE`, `MAX_TOKENS`, `EXTRA_HEADERS`).
- When `openai` is selected, `MODEL_PROVIDER` is ignored (this backend always uses the OpenAI SDK).

**Example (OpenAI SDK talking directly to a DeepSeek-compatible endpoint):**

```env
LLM_PROVIDER=openai
MODEL_NAME=deepseek-chat
API_BASE=https://api.deepseek.com/v1
API_KEY=sk-...
```

### MongoDB Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `MONGODB_URI` | `mongodb://mongodb:27017` | No | MongoDB connection string |
| `MONGODB_DATABASE` | `manus` | No | Database name |
| `MONGODB_USERNAME` | - | No | MongoDB username |
| `MONGODB_PASSWORD` | - | No | MongoDB password |

> **Note**: MongoDB configuration items are currently commented out, indicating they may be optional features or not fully implemented yet.

### Redis Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `REDIS_HOST` | `redis` | No | Redis server address |
| `REDIS_PORT` | `6379` | No | Redis server port |
| `REDIS_DB` | `0` | No | Redis database number |
| `REDIS_PASSWORD` | - | No | Redis password |

> **Note**: Redis configuration items are currently commented out, indicating they may be optional features or not fully implemented yet.

### Sandbox Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `SANDBOX_ADDRESS` | - | No | Sandbox server address |
| `SANDBOX_IMAGE` | `simpleyyt/manus-sandbox` | No | Docker sandbox image name |
| `SANDBOX_NAME_PREFIX` | `sandbox` | No | Sandbox container name prefix |
| `SANDBOX_TTL_MINUTES` | `30` | No | Sandbox time-to-live in minutes |
| `SANDBOX_NETWORK` | `manus-network` | No | Docker network name |
| `SANDBOX_CHROME_ARGS` | - | No | Chrome browser startup arguments |
| `SANDBOX_HTTPS_PROXY` | - | No | HTTPS proxy settings |
| `SANDBOX_HTTP_PROXY` | - | No | HTTP proxy settings |
| `SANDBOX_NO_PROXY` | - | No | List of addresses to exclude from proxy |

### Search Engine Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `SEARCH_PROVIDER` | `bing_web` | No | Search engine provider (`baidu`, `baidu_web`, `google`, `bing`, `bing_web`, `tavily`, `serper`, `youcom`, `keenable`, or `custom`) |

#### Baidu Search Configuration

Used only when `SEARCH_PROVIDER=baidu` (Baidu Qianfan AI Search API):

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `BAIDU_SEARCH_API_KEY` | - | Yes | Baidu Qianfan AI Search API key, get from [Baidu Qianfan Console](https://console.bce.baidu.com/qianfan/ais/console/onlineService) |

> If you don't want to apply for an API key, set `SEARCH_PROVIDER` to `baidu_web` to scrape Baidu search results directly without any key.

#### Bing Search Configuration

Used only when `SEARCH_PROVIDER=bing` (official API):

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `BING_SEARCH_API_KEY` | - | Yes | Bing Web Search API key, get from [Azure](https://www.microsoft.com/en-us/bing/apis/bing-web-search-api) |

> If you don't want to apply for an API key, set `SEARCH_PROVIDER` to `bing_web` to scrape Bing search results directly without any key.

#### Google Search Configuration

Used only when `SEARCH_PROVIDER=google`:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `GOOGLE_SEARCH_API_KEY` | - | Yes | Google Search API key |
| `GOOGLE_SEARCH_ENGINE_ID` | - | Yes | Google Custom Search Engine ID |

#### Tavily Search Configuration

Used only when `SEARCH_PROVIDER=tavily`:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `TAVILY_API_KEY` | - | Yes | Tavily Search API key, get from [tavily.com](https://tavily.com) |

#### Serper.dev Search Configuration

Used only when `SEARCH_PROVIDER=serper`. Serper.dev delivers reliable Google search results and is recommended as the default provider:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `SERPER_API_KEY` | - | Yes | Serper.dev API key, get from [serper.dev](https://serper.dev) (free tier available) |

#### You.com Search Configuration

Used only when `SEARCH_PROVIDER=youcom`. You.com provides an AI-first web search API with ranked results and snippets:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `YOUCOM_API_KEY` | - | Yes | You.com API key, get from [you.com](https://you.com) |

#### Keenable Search Configuration

Used only when `SEARCH_PROVIDER=keenable`. Keenable is a web search API for agents that returns long page excerpts. It works without an API key through its public endpoint (rate-limited per IP):

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `KEENABLE_API_KEY` | - | No | Optional Keenable API key for higher rate limits, get from [keenable.ai](https://keenable.ai) |

#### Custom Search API Configuration

Used only when `SEARCH_PROVIDER=custom`. Integrate any third-party search REST API by configuring the endpoint, credentials, and field mapping:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `SEARCH_API_URL` | - | Yes | Full URL of the search endpoint |
| `SEARCH_API_KEY` | - | No | API key for the endpoint |
| `SEARCH_API_KEY_HEADER` | `Authorization` | No | HTTP header name used to send the key (e.g. `X-API-KEY`) |
| `SEARCH_API_KEY_HEADER_PREFIX` | `Bearer ` | No | Prefix placed before the key value in the header (include trailing space, e.g. `Bearer `; set empty if the header value is the key itself) |
| `SEARCH_API_KEY_PARAM` | - | No | URL query parameter name for the key (alternative to header auth) |
| `SEARCH_API_METHOD` | `POST` | No | HTTP method: `POST` or `GET` |
| `SEARCH_QUERY_FIELD` | `q` | No | Field name for the search query in the request body / params |
| `SEARCH_RESULT_FIELD` | `results` | No | Dot-separated path to the results array in the JSON response (e.g. `web.results`) |
| `SEARCH_TITLE_FIELD` | `title` | No | Field name for the result title |
| `SEARCH_LINK_FIELD` | `link` | No | Field name for the result URL |
| `SEARCH_SNIPPET_FIELD` | `snippet` | No | Field name for the result snippet / description |

**Common integration examples:**

- **Serper.dev (POST)**
  ```env
  SEARCH_PROVIDER=custom
  SEARCH_API_URL=https://google.serper.dev/search
  SEARCH_API_KEY=your-serper-key
  SEARCH_API_KEY_HEADER=X-API-KEY
  SEARCH_API_KEY_HEADER_PREFIX=
  SEARCH_RESULT_FIELD=organic
  ```

- **SerpAPI (GET)**
  ```env
  SEARCH_PROVIDER=custom
  SEARCH_API_URL=https://serpapi.com/search
  SEARCH_API_KEY=your-serpapi-key
  SEARCH_API_KEY_PARAM=api_key
  SEARCH_API_METHOD=GET
  SEARCH_RESULT_FIELD=organic_results
  ```

- **Brave Search API (GET)**
  ```env
  SEARCH_PROVIDER=custom
  SEARCH_API_URL=https://api.search.brave.com/res/v1/web/search
  SEARCH_API_KEY=your-brave-key
  SEARCH_API_KEY_HEADER=X-Subscription-Token
  SEARCH_API_KEY_HEADER_PREFIX=
  SEARCH_API_METHOD=GET
  SEARCH_RESULT_FIELD=web.results
  SEARCH_SNIPPET_FIELD=description
  ```

### Authentication Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `AUTH_PROVIDER` | `password` | No | Authentication provider (`password`, `none`, or `local`) |
| `SHOW_GITHUB_BUTTON` | `true` | No | Whether to show the GitHub button in the top bar |
| `GITHUB_REPOSITORY_URL` | `https://github.com/simpleyyt/ai-manus` | No | GitHub button target URL |

#### Password Authentication Configuration

Used only when `AUTH_PROVIDER=password`:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `PASSWORD_SALT` | - | No | Password encryption salt |
| `PASSWORD_HASH_ROUNDS` | `10` | No | Password hash rounds |

#### Local Authentication Configuration

Used only when `AUTH_PROVIDER=local`:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `LOCAL_AUTH_EMAIL` | `admin@example.com` | No | Local admin email |
| `LOCAL_AUTH_PASSWORD` | `admin` | No | Local admin password |

### JWT Configuration

JWT is used for signing file / VNC URLs, plus an optional grace period for legacy login JWTs (`SESSION_JWT_GRACE_ENABLED`). Browser login itself issues an opaque Redis session (see the next section).

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `JWT_SECRET_KEY` | `your-secret-key-here` | Yes | JWT signing key (must be changed in production) |
| `JWT_ALGORITHM` | `HS256` | No | JWT signing algorithm |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | No | Access token expiration time in minutes |
| `JWT_REFRESH_TOKEN_EXPIRE_DAYS` | `7` | No | Refresh token expiration time in days |

### Login Session Configuration

`/auth/login` returns `access_token` as a Redis `session_id` (not a JWT). Browsers use an HttpOnly Cookie; apps use `Authorization: Bearer <session_id>`. WebSockets use the same Cookie / Bearer header — the `?token=` query parameter is not supported.

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `SESSION_COOKIE_NAME` | `session_id` | No | Browser cookie name |
| `SESSION_WEB_TTL_DAYS` | `14` | No | Web session TTL in days |
| `SESSION_APP_TTL_DAYS` | `30` | No | App Bearer session TTL in days |
| `SESSION_COOKIE_SECURE` | `false` | No | Set `true` behind HTTPS |
| `SESSION_COOKIE_SAMESITE` | `lax` | No | Cookie SameSite: `lax` / `strict` / `none` |
| `SESSION_JWT_GRACE_ENABLED` | `true` | No | Whether to still accept legacy JWT access tokens during migration |

### Email Configuration

Used only when `AUTH_PROVIDER=password`:

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `EMAIL_HOST` | - | No | SMTP server address |
| `EMAIL_PORT` | `587` | No | SMTP server port |
| `EMAIL_USERNAME` | - | No | Email username |
| `EMAIL_PASSWORD` | - | No | Email password |
| `EMAIL_FROM` | - | No | Sender email address |

### Task Backend Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `TASK_BACKEND` | `local` | No | Agent task execution backend: `local` (run inside the backend process) or `celery` (dispatch to distributed Celery workers) |
| `CELERY_BROKER_URL` | - | No | Custom Celery broker URL; defaults to the Redis configuration above |

#### Using the Celery Task Backend

With `TASK_BACKEND=celery`, agent tasks no longer run inside the backend process but are dispatched to dedicated Celery worker containers, allowing the backend to scale horizontally. Events still stream back through Redis Streams, so frontend behavior is unchanged.

Workers reuse the backend image and start via the `start_worker.sh` script; just add an extra worker service to your compose file:

```yaml
  worker:
    image: simpleyyt/manus-backend:latest
    command: ["./start_worker.sh"]
    depends_on:
      - mongodb
      - redis
    restart: unless-stopped
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
    networks:
      - manus-network
    env_file:
      - .env
    environment:
      - TASK_BACKEND=celery
```

Notes:

- Workers must share the **same `.env` configuration** as the backend (model, MongoDB, Redis, sandbox, etc.), since they access these services directly while executing tasks.
- Workers need `/var/run/docker.sock` mounted to create and connect to sandbox containers; it can be omitted in development mode with a fixed sandbox (`SANDBOX_ADDRESS=sandbox`).
- Each agent task occupies one worker process for its whole run; use the `CELERY_CONCURRENCY` env var (default `4`) to bound how many agent sessions execute in parallel, and `CELERY_LOG_LEVEL` (default `INFO`) to control the log level.
- Workers can also be started without a container: `cd backend && ./start_worker.sh`.

### MCP Configuration

| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `MCP_CONFIG_PATH` | `/etc/mcp.json` | No | MCP configuration file path |

### Log Configuration
| Configuration | Default Value | Required | Description |
|---------------|---------------|----------|-------------|
| `LOG_LEVEL` | `INFO` | No | Log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) |

