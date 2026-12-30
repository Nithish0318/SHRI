# SHRI Intelligence Providers

- **Local Commands (`local_commands`):** Deterministic offline handler for `time`, `status`, `open calculator/notepad/explorer`, `note`, `remind`, and `help`.
- **Ollama (`ollama`):** Loopback-only (`127.0.0.1:11434`) local model discovery with RAM check. Never auto-downloads models.
- **Gemini API (`gemini`):** Lazy-imported `google-genai` adapter requiring `paid_api_enabled=true` and `gemini_api_key` in Windows Credential Manager.
- **OpenAI API (`openai`):** Lazy-imported `openai` adapter requiring `paid_api_enabled=true` and `openai_api_key` in Windows Credential Manager.
- **ChatGPT Plan (`chatgpt_plan`):** Official Sign in with ChatGPT PKCE scaffold; remains unavailable in personal builds without verified official client eligibility.
- **Routing & Budget:** Local commands run first. Paid providers warn at 80% estimated monthly budget and block at 100%. No silent provider switches.
