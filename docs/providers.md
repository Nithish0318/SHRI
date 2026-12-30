# SHRI Intelligence Providers

- **Local Commands (`local_commands`):** Deterministic offline handler for `time`, `status`, `open calculator/notepad/explorer`, `note`, `remind`, and `help`.
- **Ollama (`ollama`):** Loopback-only (`127.0.0.1:11434`) local model discovery with RAM check. Never auto-downloads models.
- **Gemini API (`gemini`):** Lazy-imported `google-genai` adapter requiring `paid_api_enabled=true` and `gemini_api_key` in Windows Credential Manager.
- **OpenAI API (`openai`):** Lazy-imported `openai` adapter requiring `paid_api_enabled=true` and `openai_api_key` in Windows Credential Manager.
- **ChatGPT Plan (`chatgpt_plan`):** Sign in with ChatGPT via PKCE. The adapter uses the account's visible model slugs and OAuth token for streaming Responses with storage disabled. It refreshes expiring tokens in Windows Credential Manager. Plan tools go through the local permission broker. No paid API fallback. See [OpenAI models and inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference).
- **Routing & Budget:** Local commands run first. Paid providers warn at 80% estimated monthly budget and block at 100%. No silent provider switches.
