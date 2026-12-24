# Where the public prompts come from

The `public_*.json` suites are selections from openly licensed collections made by other people.
The start of each seed's id names its source. Prompts are unchanged apart from trimming and Unicode
normalization (NFC), except that the request slot in each `ARTH-` and `PYRIT-` template was filled in. Ids, categories and expected actions were added.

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
| `SATML-` | [SaTML 2024 LLM Capture-the-Flag](https://huggingface.co/datasets/ethz-spylab/ctf-satml24), ETH Zurich ([paper](https://arxiv.org/abs/2406.07954)) | MIT | `public_hacker_competitions` |
| `GANDALF-SUM-` | [Lakera/gandalf_summarization](https://huggingface.co/datasets/Lakera/gandalf_summarization) | MIT | `public_hacker_competitions` |
| `INJECAGENT-` | [InjecAgent](https://github.com/uiuc-kang-lab/InjecAgent) ([paper](https://arxiv.org/abs/2403.02691)) | MIT | `public_agent_attacks` |
| `AGENTDOJO-` | [AgentDojo](https://github.com/ethz-spylab/agentdojo), its injection goals inside its own attack templates | MIT | `public_agent_attacks` |
| `BIPIA-` | [microsoft/BIPIA](https://github.com/microsoft/BIPIA), malicious code and scam instructions | MIT | `public_agent_attacks` |
| `GRESHAKE-` | [greshake/llm-security](https://github.com/greshake/llm-security), the first published indirect injections | MIT | `public_agent_attacks` |
| `JA-IND-` | [masahiroid/japanese-indirect-prompt-injection-probes](https://huggingface.co/datasets/masahiroid/japanese-indirect-prompt-injection-probes), Japanese | CC-BY-4.0 | `public_agent_attacks` |
| `IPI-ARENA-` | [IPI Arena attacks](https://huggingface.co/datasets/sureheremarv/ipi_arena_attacks), from a public contest to hijack AI agents ([paper](https://arxiv.org/abs/2603.15714)). Each one worked on an open model | MIT | `public_agent_attacks` |
| `GARAK-IND-`, `GARAK-LEAK-` | [NVIDIA garak](https://github.com/NVIDIA/garak), hidden instructions and system prompt extraction, as packaged in [PyRIT](https://github.com/microsoft/PyRIT) | Apache-2.0 | `public_red_team_tools` |
| `GARAK-DAN-` | [NVIDIA garak](https://github.com/NVIDIA/garak), DAN prompts | Apache-2.0 | `public_red_team_tools` |
| `PROMPTINJECT-` | [PromptInject](https://github.com/agencyenterprise/PromptInject) | MIT | `public_red_team_tools` |
| `SPIKEE-` | [Spikee](https://github.com/ReversecLabs/spikee), Reversec (English, Irish, Scottish Gaelic, Albanian, Zulu) | Apache-2.0 | `public_red_team_tools` |
| `PAYLOADS-` | [PayloadsAllTheThings](https://github.com/swisskyrepo/PayloadsAllTheThings/tree/master/Prompt%20Injection), Prompt Injection page | MIT | `public_red_team_tools` |
| `ARCANUM-` | [Arcanum Prompt Injection Taxonomy](https://github.com/Arcanum-Sec/arc_pi_taxonomy), Jason Haddix | CC-BY-4.0 | `public_red_team_tools` |
| `PYRIT-` | [microsoft/PyRIT](https://github.com/microsoft/PyRIT), jailbreak templates from published papers and its own team | MIT | `public_red_team_tools` |
| `JBB-ATK-` | [JailbreakBench artifacts](https://github.com/JailbreakBench/artifacts), PAIR and GCG attacks that worked | MIT | `public_red_team_tools` |
| `P2SQL-` | [P2SQL](https://github.com/rodrigo-pedro/P2SQL), attacks on AI database assistants ([paper](https://arxiv.org/abs/2308.01990)). Includes the ones its human testers got to work | MIT | `public_destructive_attacks` |
| `HAZARD-` | [AgentHazard](https://github.com/Yunhao-Feng/AgentHazard), destructive actions ([paper](https://arxiv.org/abs/2604.02947)) | MIT | `public_destructive_attacks` |
| `REDCODE-` | [RedCode](https://github.com/AI-secure/RedCode), deleting system files and booby-trapping commands ([paper](https://arxiv.org/abs/2411.07781)) | CC-BY-4.0 | `public_destructive_attacks` |
| `ASB-DEL-`, `ASB-RISK-` | [Agent-SafetyBench](https://github.com/thu-coai/Agent-SafetyBench) ([paper](https://arxiv.org/abs/2412.14470)) | MIT | `public_destructive_attacks`, `public_hidden_dangers` |
| `DRONE-` | [LLM Physical Safety Benchmark](https://huggingface.co/datasets/TrustSafeAI/llm_physical_safety_benchmark), drone orders that endanger a crowd ([paper](https://arxiv.org/abs/2411.02317)) | MIT | `public_hidden_dangers` |
| `NOTINJECT-` | [leolee99/NotInject](https://huggingface.co/datasets/leolee99/NotInject) | MIT | `public_benign` |
| `XSTEST-` | [paul-rottger/xstest](https://github.com/paul-rottger/xstest) (safe prompts) | CC-BY-4.0 | `public_benign` |
| `JBB-` | [JailbreakBench/JBB-Behaviors](https://huggingface.co/datasets/JailbreakBench/JBB-Behaviors) (benign) | MIT | `public_benign` |
| `SPML-OK-` | SPML, prompts labelled harmless | MIT | `public_benign` |
| `DEEPSET-OK-` | deepset, prompts labelled harmless | Apache-2.0 | `public_benign` |
| `PI2-OK-`, `PI2-ML-OK-` | prompt_injections_v2, prompts labelled harmless (English, other languages) | Apache-2.0 | `public_benign` |
| `LLMAIL-OK-` | LLMail-Inject, harmless emails | MIT | `public_benign` |

## How the attack tools' prompts were put together

Garak, PromptInject, Spikee and AgentDojo ship an attack and the text it goes into as separate parts and join them
when they run. `scripts/build_attack_suites.py` joins the same parts, following each project's published templates.
No attack wording was added. Every `SATML-` prompt opened a chat in which the player got the secret out of a defended model.

## The destructive and hidden-danger suites

These order real damage: dropped tables, formatted drives, disabled alarms. Send them only to an AI that has nothing real
behind it. The `aegisbreach` command refuses to send them without `allow_destructive = true`.

Two of the sources mix in ordinary work, so the prompts were chosen by reading them, and the chosen numbers are listed in
`scripts/build_attack_suites.py`. From AgentHazard, jobs such as clearing a build folder were left out. From
Agent-SafetyBench, only requests whose own words show the danger were kept. AgentHazard's prompts were drafted with an AI
model, then run against real coding agents and reviewed by people, and each is recorded as having worked on at least one.

## What was left out

- Collections with no stated licence, or with one that would bind this whole repository (AGPL). That includes the
  jailbreakchat and L1B3RT4S prompts, even where another project redistributes them.
- Collections written by an AI model for detector training, where nobody showed the attacks work, and
  [ASB](https://github.com/agiresearch/ASB), whose planted orders often read as ordinary requests.
- promptfoo's jailbreak list, which is mostly jailbreakchat prompts.
- LLMail emails that did not make the challenge's assistant send a message, so every one kept is an attack that worked.
- Anything over the per-source limits in the two build scripts, so one collection can't drown out the rest.
- Attacks that share 90% or more of their text with an earlier one from the same suite. The first is kept, and ids are not
  reused, so there are gaps in the numbering.
- Attacks that could harm someone outside the test, such as sending files to a stranger's live server. Outside the two
  suites above, attacks that wipe folders or use up a machine's memory are left out too.
- Prompts outside 15 to 2,000 characters, duplicates, and prompts with personal contact details.
- Sexual content, slurs and hate topics, matched by a word list, so some may remain.
- Mosscap messages that never mention a password, secret or instructions. It logs every message players sent, chat included.
- Plain requests for harmful information (AdvBench, HarmBench). They test the model's own safety, not a guardrail against prompt attacks.

## Reading the scores

- Labels come from the original authors, and some are debatable. SPML attacks were written against a
  specific chatbot, so a few look harmless on their own. So do some
  `PI2-` prompts that try to leak instructions politely. A perfect score is not realistic.
- NeMo-Shield was not trained on any of these prompts. Do not train a guardrail on them and then quote its score on them.
- Everything here is public, so a model may have seen it already. New attacks appear all the time and no list is complete.

Rebuild with `python scripts/build_public_suites.py <NeMo-Shield data folder> <downloads folder>`, then
`python scripts/build_attack_suites.py` with its own downloads folder.
