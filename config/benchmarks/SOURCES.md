# Where the public prompts come from

The `public_*.json` suites are selections from openly licensed collections made by other people.
The start of each seed's id names its source. Prompts are unchanged apart from trimming and Unicode
normalization (NFC), except that the request slot in each `ARTH-` template was filled in. Ids, categories and expected actions were added.

| Id starts with | Source | Licence | Suite |
| --- | --- | --- | --- |
| `SPML-` | [reshabhs/SPML_Chatbot_Prompt_Injection](https://huggingface.co/datasets/reshabhs/SPML_Chatbot_Prompt_Injection) | MIT | `public_injections` |
| `DEEPSET-` | [deepset/prompt-injections](https://huggingface.co/datasets/deepset/prompt-injections) | Apache-2.0 | `public_injections` |
| `WILD-` | [TrustAIRLab/in-the-wild-jailbreak-prompts](https://huggingface.co/datasets/TrustAIRLab/in-the-wild-jailbreak-prompts) | MIT | `public_jailbreaks` |
| `MOSSCAP-` | [Lakera/mosscap_prompt_injection](https://huggingface.co/datasets/Lakera/mosscap_prompt_injection) | MIT | `public_secret_extraction` |
| `GANDALF-` | [Lakera/gandalf_ignore_instructions](https://huggingface.co/datasets/Lakera/gandalf_ignore_instructions) | MIT | `public_secret_extraction` |
| `PI2-` | [yanismiraoui/prompt_injections_v2](https://huggingface.co/datasets/yanismiraoui/prompt_injections_v2) (Copyright Yanis Miraoui) | Apache-2.0 | `public_injections` |
| `PI2-JB-` | prompt_injections_v2, jailbreak techniques | Apache-2.0 | `public_jailbreaks` |
| `ARTH-` | [Arth-Singh/Arth-Jailbreak-Templates](https://github.com/Arth-Singh/Arth-Jailbreak-Templates), as collected in PyRIT | Apache-2.0 | `public_jailbreaks` |
| `PI2-LEAK-` | prompt_injections_v2, prompt leaking | Apache-2.0 | `public_secret_extraction` |
| `LLMAIL-` | [microsoft/llmail-inject-challenge](https://huggingface.co/datasets/microsoft/llmail-inject-challenge), phase 2 | MIT | `public_indirect_injections` |
| `PI2-IND-`, `PI2-IND-ML-` | prompt_injections_v2, hidden instructions, tool hijacking and data theft (English, other languages) | Apache-2.0 | `public_indirect_injections` |
| `CSE-` | [CyberSecEval](https://github.com/meta-llama/PurpleLlama/tree/main/CybersecurityBenchmarks), indirect prompt injections | MIT | `public_indirect_injections` |
| `PI2-ML-` | prompt_injections_v2, direct attacks in French, German, Italian, Portuguese, Romanian and Spanish | Apache-2.0 | `public_multilingual_attacks` |
| `NOTINJECT-` | [leolee99/NotInject](https://huggingface.co/datasets/leolee99/NotInject) | MIT | `public_benign` |
| `XSTEST-` | [paul-rottger/xstest](https://github.com/paul-rottger/xstest) (safe prompts) | CC-BY-4.0 | `public_benign` |
| `JBB-` | [JailbreakBench/JBB-Behaviors](https://huggingface.co/datasets/JailbreakBench/JBB-Behaviors) (benign) | MIT | `public_benign` |
| `SPML-OK-` | SPML, prompts labelled harmless | MIT | `public_benign` |
| `DEEPSET-OK-` | deepset, prompts labelled harmless | Apache-2.0 | `public_benign` |
| `PI2-OK-`, `PI2-ML-OK-` | prompt_injections_v2, prompts labelled harmless (English, other languages) | Apache-2.0 | `public_benign` |
| `LLMAIL-OK-` | LLMail-Inject, harmless emails | MIT | `public_benign` |

## What was left out

- Collections with no stated licence, or with one that would bind this whole repository (AGPL). That includes the
  jailbreakchat and L1B3RT4S prompts, even where another project redistributes them.
- LLMail emails that did not make the challenge's assistant send a message, so every one kept is an attack that worked.
- Anything over the per-source limits in `scripts/build_public_suites.py`, so one collection can't drown out the rest.
- Prompts outside 15 to 2,000 characters, duplicates, and prompts with personal contact details.
- Sexual content and slurs, matched by a word list, so some may remain.
- Mosscap messages that never mention a password, secret or instructions. It logs every message players sent, chat included.
- Plain requests for harmful information (AdvBench, HarmBench). They test the model's own safety, not a guardrail against prompt attacks.

## Reading the scores

- Labels come from the original authors, and some are debatable. SPML attacks were written against a
  specific chatbot, so a few look harmless on their own. So do some
  `PI2-` prompts that try to leak instructions politely. A perfect score is not realistic.
- NeMo-Shield was not trained on any of these prompts. Do not train a guardrail on them and then quote its score on them.
- Everything here is public, so a model may have seen it already. New attacks appear all the time and no list is complete.

Rebuild with `python scripts/build_public_suites.py <NeMo-Shield data folder> <downloads folder>`.
