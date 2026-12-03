# Optional local AI on macOS

The portable app works without a language model. AI features are unavailable until a local model server is ready; there is no cloud fallback and no API key is required.

## Supported setup
The bundled manager currently supports macOS with launchd only. Install llama.cpp from its official Homebrew package (brew install llama.cpp) if llama-server is absent. Then run from the project folder:

    python3 scripts/local_model.py download
    python3 scripts/local_model.py start
    python3 scripts/local_model.py status
    python3 scripts/local_model.py stop

The download is explicit: start never downloads a model. The manager fetches official Qwen/Qwen3-4B-GGUF Q4_K_M, about2.50GB, pinned to revision bc640142c66e1fdd12af0bd68f40445458f3869b and SHA2567485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5. It requires model size plus4GiB free disk headroom. Model weights, user media, keys and machine configuration are not included in the portable package.

The optional server binds only127.0.0.1:43894 with alias moa-qwen3-4b,8192context,one slot. The manager uses its own launchd label local.moa.text-model and does not install login startup. Stop affects only that model service. The application client rejects redirects and ignores network proxies.

Non-macOS manager startup is not supported. A compatible llama-server can theoretically be started manually at the same fixed loopback endpoint and alias, but this path has not been verified and the API URL is intentionally not editable in the UI.

## Data and output
Only public model weights are downloaded. Stories and reference notes stay on the local computer during inference. The model reads saved transcripts/notes, not video frames or audio. Suggestions are read-only until explicitly applied. Compare them with your original: small local models may omit detail or change emphasis. Timing is based on syllable/word counts, not generated speech. Overlong story-rewrite inputs are rejected rather than silently truncated. Reference analysis has a separate bounded-evidence path: it uses up to40 saved notes and40 valid transcript segments, capped at60 combined records, with800 characters per note and500 per segment. When records or text are omitted, the response explicitly warns that coverage is partial; later scenes or the ending may be absent. It reports only1–4 supported structural stages and does not invent missing stages or claim to have analyzed the whole video.

## Sources and license
- Qwen official model and Apache2.0 license: https://huggingface.co/Qwen/Qwen3-4B-GGUF
- llama.cpp server: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md

