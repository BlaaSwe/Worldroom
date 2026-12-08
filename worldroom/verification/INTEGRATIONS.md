# Agent and model verification

Observed on 7 December 2026 using disposable Tern Reach worlds. These receipts concern the clients and model revisions named in each file.

| Path | Observed outcome | Evidence |
|---|---|---|
| Codex native account over stdio | Codex requested scoped context and submitted a three-item proposal. Review accepted the fact and ambiguous analogy, kept the open question, rejected the alternative, and preserved the original numbered answer across reopening. The negotiated MCP revision was 2026-07-28. | [Native account run](native-codex-current.json) · [Consequence investigation](codex-investigation.json) |
| Claude Code | The actual client connected to the stdio bridge. Its native account status reported signed out during the current audit. Authenticated inference remains unverified. | [Client MCP handshake](claude.json) · [Account status](native-claude-current.json) |
| Local text and model switching | Ollama served two separately identified cached models from a container with only loopback access. Their requests used the same audience-projected packet and world revision. Both produced text. | [Two-model receipt](offline-text-current.json) |
| Local cancellation | Worldroom cancelled after streamed output arrived, suppressed the late result and kept world state intact. The runtime's final usage and termination at the far end of the connection are unknown. | [Cancellation receipt](offline-cancel-current.json) |
| Local scoped evidence tool | With a single permitted record explicitly identified in the prompt, Qwen3:4b invoked the actual evidence tool. The broker served the authorized record, the model received its result in a second request, and the branch stayed unchanged. Open-ended prompts either produced no tool call or requested invalid or out-of-scope arguments. | [Two-call receipt](offline-tools-single.json) · [Open-ended Qwen3](offline-tools-current.json) · [Qwen2.5 validation](offline-tools-qwen-small.json) · [FunctionGemma scope check](offline-tools-functiongemma.json) |
| Local embeddings | A separately selected embedding model ranked only the released records in the synthetic world. | [Embedding receipt](offline-embeddings-current.json) |
| Local vision | A real vision model received 180 bytes of approved, sanitized pixels and identified the blue square. It also described a white border absent from the source image. Its output remained separate from the world. | [Vision receipt and synthetic answer](offline-vision-current.json) |
| Owner review of a scoped visual result | The owner staged the model's blue square and invented border wording as a private observation, pinned to the original asset version, full-image region and rendition hash. The projected job receipt and branch head were preserved. A prior empty answer exposed an empty-draft bug. The service now rejects empty answers before staging. | [Region-linked proposal](offline-visual-trait-current.json) · [Earlier failed attempt](offline-visual-empty-previous.json) |
| OpenAI Responses and Claude Messages | The machine had neither app API credential in its service environment or Worldroom vault at audit time. Paid inference, hosted vision, image generation, embedding and tool execution remain provider-dependent release gates. Local HTTP fixture tests cover wire formats, adapter behavior and disclosure. | [Paid preflight](cloud-preflight-current.json) · [Automated contracts](../tests/test_integrations.py) |

Real Qwen and SmolLM investigations varied in quality. Version-checked citations signal that the referenced records were visible. A creator still needs to judge whether the evidence supports the proposed consequence. The independent Codex fixture identified a plausible mechanism, alternative mechanisms, and missing measurements. [Qwen finding](offline-qwen-investigation.json) · [SmolLM finding](offline-investigation.json) · [Codex finding](codex-investigation.json)

## Reproduce the gates

Run from the source project with its installed Python environment. The native agent starts in an empty temporary working directory. The broker grants only context and proposal tools. No user project is selected. Client-native sign-in and app-provider keys are independent.

```powershell
python tests/live_external_agent.py --client codex --run --receipt codex.json
python tests/live_external_agent.py --client claude
python tests/live_external_agent.py --client claude --run --claude-max-usd 0.25 --receipt claude.json
```

The second command queries account status. To close the Claude native inference gate, sign into the installed client with its own supported native account, approve the stated synthetic run and choose its native spending ceiling. Use a clean native configuration for isolated tests. `--claude-config-dir` selects that already signed-in configuration. The gate uses restricted mode, no built-in tools, a strict MCP server list and a temporary working directory. An installed binary outside PATH can be selected with `--executable`. [Claude CLI reference](https://code.claude.com/docs/en/cli-reference) · [Codex CLI reference](https://developers.openai.com/codex/cli/reference/)

For app-run text, select one provider API account, authorize one fixed set of paid units, and configure its API key in Worldroom's OS vault or the local service environment. Neither the tests nor the application need the key in chat or on the command line. The first example authorizes up to one cloud inference request, 16,000 serialized text-input bytes across that job and 512 text-output tokens. A metadata probe precedes inference. There are zero automatic retries. The switch case adds an installed Ollama model using a fresh preview at the same revision. The independent cancellation case requires a second, separately approved request.

```powershell
python tests/live_provider.py --provider openai --model MODEL_ID --tokens 512 --input-bytes 16000 --allow-paid --max-paid-calls 1 --max-paid-input-bytes 16000 --max-paid-output-tokens 512 --switch-provider ollama --switch-model LOCAL_MODEL_ID --receipt switch.json
python tests/live_provider.py --provider openai --model MODEL_ID --operation cancel --tokens 512 --allow-paid --max-paid-calls 1 --max-paid-input-bytes 16000 --max-paid-output-tokens 512 --receipt cancel.json
```

Use the exact model ID available to the configured account. Select `--provider anthropic` to test the separate Claude Messages adapter. A cancellation that occurs after the model has already finished does not pass the live cancellation gate.

Hosted capability probes are optional and require feature-specific models, account permissions and a separate unit approval. The image fixture is a 64 by 64 synthetic square. Text and vision use one inference request. The tool workflow can make two requests, with a single projected evidence lookup. Embeddings use three inputs including the query. Image generation requests one 1024 by 1024 image. The test runner checks the aggregate limits **before** dispatching any generation. Add the relevant switches to the preceding paid command.

| Operation | Additional or changed switches |
|---|---|
| Vision | `--operation vision --max-paid-input-images 1 --max-paid-raster-bytes 1024` |
| Scoped lookup | `--operation tools --max-paid-calls 2` |
| Embeddings | `--operation embeddings --max-paid-embedding-inputs 3` |
| Generate concept image | `--operation image --max-paid-images 1` |

A strict USD ceiling stops the live API harness before sending any cloud request. Vendor price, forwarding, discounts, retention and billing belong to the configured endpoint and account. A project spending notification is not sufficient evidence of a hard billing ceiling. [OpenAI pricing](https://developers.openai.com/api/docs/pricing) · [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)

**Account-dependent gates.** The planned cross-provider case needs one authorized hosted text model plus an available local text model. The number of app-run API keys needed for that case is one. Hosted cancellation requires its own approved request. Native Claude coverage requires a signed-in Claude Code client separately. Hosted image generation, per-vendor tools, hosted vision and a second provider API are additional feature-specific checks; authorize each independently. The offline fixture runs already cover model switching between two local weights, actual streamed cancellation, actual vision and actual embeddings.

For an ordinary local app test, use `live_provider.py --provider ollama --model MODEL_ID` and an optional `--endpoint`. To establish offline operation, run the supplied wrapper against an **already running**, network-isolated Docker container that has Python 3 and a local Ollama service on port 11434. Cache the selected weights before testing. The wrapper checks Docker's network mode, interfaces and failed outside connection, and relays the application's normal model HTTP traffic over local Docker stdio. Bind no host ports and keep the model store read-only during inference.

```powershell
python tests/offline_model_gate.py --container MODEL_CONTAINER --model qwen2.5:1.5b --switch-model smollm2:135m --receipt offline-switch.json
python tests/offline_model_gate.py --container MODEL_CONTAINER --model qwen2.5:1.5b --operation cancel --tokens 512 --receipt offline-cancel.json
python tests/offline_model_gate.py --container MODEL_CONTAINER --model qwen3:4b --operation tools --single-tool-fixture --tokens 1024 --receipt offline-tools.json
python tests/offline_model_gate.py --container MODEL_CONTAINER --model all-minilm:22m --operation embeddings --receipt offline-embeddings.json
python tests/offline_model_gate.py --container MODEL_CONTAINER --model moondream:1.8b --operation vision --stage-observation --receipt offline-observation.json
```
