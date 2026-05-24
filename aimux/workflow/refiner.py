"""Prompt refinement layer.

Rewrites a vague user request into a clearer execution prompt. Calls a cheap
model when available, falls back to a deterministic template otherwise. The
caller always gets back a ``RefinementResult`` and can decide whether to use
the refined prompt or the original.
"""

from __future__ import annotations

from aimux.util.text import truncate, section

import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import refinement_config
from aimux.constants import MODES
from aimux.cooldowns.manager import CooldownManager
from aimux.models.registry import as_list, load_models
from aimux.models.scoring import rough_token_estimate, score_model
from aimux.paths import SESSION_LOG
from aimux.types import ModelProfile, RefinementResult, RoutingRequest
from aimux.workflow.context import git_context

if TYPE_CHECKING:  # pragma: no cover
    from aimux._monolith import TerminalRenderer



def detect_language(text: str) -> str:
    lowered = text.lower()
    portuguese_markers = (
        " faz ",
        "esta alteração",
        "alteração",
        "melhorar",
        "corrigir",
        "revisar",
        "implementar",
        "faça",
    )
    padded = f" {lowered} "
    if any(marker in padded for marker in portuguese_markers):
        return "portuguese"
    return "english"


def output_language(raw_input: str, config_value: str) -> str:
    value = str(config_value or "preserve").lower()
    if value in {"english", "portuguese"}:
        return value
    return detect_language(raw_input)


def detected_project_type() -> str:
    root = _mono.PROJECT_ROOT
    markers = []
    if (root / "package.json").exists():
        markers.append("node/javascript")
    if (root / "pyproject.toml").exists() or (root / "requirements.txt").exists():
        markers.append("python")
    if (root / "Cargo.toml").exists():
        markers.append("rust")
    if (root / "go.mod").exists():
        markers.append("go")
    return ", ".join(markers) if markers else "unknown"


def git_branch() -> str:
    from aimux.workflow.context import run_command  # noqa: PLC0415

    code, output = run_command(["git", "branch", "--show-current"], timeout=10)
    if code != 0 or not output.strip():
        return "unknown"
    return output.strip()


def previous_session_summary() -> str:
    if not SESSION_LOG.exists():
        return "No previous session recorded."
    lines = [line for line in SESSION_LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return "No previous session recorded."
    summaries = []
    for line in lines[-3:]:
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        summaries.append(
            f"{item.get('workflow', 'unknown')} / {item.get('selected_model', item.get('model_hint', 'unknown'))}: {item.get('task', '')}"
        )
    return "\n".join(summaries) if summaries else "No previous session recorded."


def refiner_metadata(workflow_guess: str) -> str:
    status, _diff_stat, _commits = git_context()
    return "\n".join(
        [
            f"current_working_directory: {_mono.PROJECT_ROOT}",
            f"git_branch: {git_branch()}",
            "git_status:",
            status or "clean or unavailable",
            f"previous_session_summary:\n{previous_session_summary()}",
            f"detected_project_type: {detected_project_type()}",
            f"active_workflow_guess: {workflow_guess}",
        ]
    )


def render_refiner_prompt(
    raw_input: str,
    workflow_guess: str,
    metadata: str,
    language: str,
    max_output_chars: int,
) -> str:
    template = _mono.load_prompt_template("refiner")
    return template.format(
        raw_input=raw_input,
        workflow_guess=workflow_guess,
        metadata=metadata,
        output_language=language,
        max_output_chars=max_output_chars,
    )


def select_refiner_model(
    config: dict[str, Any],
    refine_cfg: dict[str, Any],
    cooldowns: CooldownManager | None = None,
) -> ModelProfile | None:
    selector = refine_cfg.get("model_selector", {}) or {}
    mode = str(selector.get("mode", "cheap"))
    if mode not in MODES:
        mode = "cheap"
    disabled_providers = set(as_list(config.get("disabled_providers")))
    disabled_tools = set(as_list(config.get("disabled_tools")))
    cooldowns = cooldowns or CooldownManager(config)
    candidates = [
        model
        for model in load_models(config)
        if model.enabled
        and model.provider not in disabled_providers
        and model.tool not in disabled_tools
        and cooldowns.is_available(model)
    ]
    if not candidates:
        return None
    request = RoutingRequest(workflow="summarize", routing_mode=mode, context_token_estimate=rough_token_estimate("refine"))
    preferred_capabilities = set(as_list(selector.get("preferred_capabilities")))
    scored = []
    for model in candidates:
        item = score_model(model, request)
        if item is None:
            continue
        item.score += sum(model.capabilities.get(cap, 0) for cap in preferred_capabilities) / 10
        scored.append(item)
    scored.sort(key=lambda item: item.score, reverse=True)
    return scored[0].model if scored else None


def run_external_refiner(
    config: dict[str, Any],
    run_dir: Path,
    refiner_prompt: str,
    raw_input: str,
    workflow_guess: str,
    refiner_model: ModelProfile | None,
    max_output_chars: int,
) -> str | None:
    command_template = config.get("prompt_refinement_command")
    if not command_template:
        return None
    refiner_prompt_file = run_dir / "refiner_prompt.txt"
    refiner_prompt_file.write_text(refiner_prompt, encoding="utf-8")
    replacements = {
        "{refiner_prompt_file}": shlex.quote(str(refiner_prompt_file)),
        "{raw_input}": shlex.quote(raw_input),
        "{workflow_guess}": shlex.quote(workflow_guess),
        "{model_id}": shlex.quote(refiner_model.id if refiner_model else ""),
        "{provider}": shlex.quote(refiner_model.provider if refiner_model else ""),
    }
    rendered = str(command_template)
    for placeholder, value in replacements.items():
        rendered = rendered.replace(placeholder, value)
    command = shlex.split(rendered)
    if not command:
        return None
    proc = subprocess.run(
        command,
        cwd=_mono.PROJECT_ROOT,
        input=refiner_prompt,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "refiner command failed").strip())
    return truncate((proc.stdout or "").strip(), max_output_chars)


def local_refine(raw_input: str, workflow_guess: str, language: str, max_output_chars: int) -> str:
    ambiguous = len(raw_input.split()) <= 4 or any(
        phrase in raw_input.lower()
        for phrase in (
            "this",
            "it",
            "better",
            "the change",
            "esta alteração",
            "isto",
            "isso",
        )
    )
    if language == "portuguese":
        templates = {
            "review": "Revise o diff atual, o git status e o contexto relevante do repositório. Procure bugs, regressões, riscos de segurança, problemas de performance e inconsistências arquiteturais. Não modifique arquivos a menos que isso seja explicitamente solicitado. Retorne achados priorizados com referências a arquivos/linhas quando possível, impacto, sugestão de correção e perguntas em aberto.",
            "debug": "Execute apenas diagnósticos seguros configurados, inspecione a saída dos testes ou erros, identifique a causa raiz, proponha a menor correção segura, evite alterações não relacionadas e rode novamente os testes relevantes se disponíveis. Peça confirmação antes de ações destrutivas ou mudanças amplas.",
            "implement": "Usando o contexto atual do repositório, identifique a alteração pretendida e implemente a menor mudança segura. Preserve o estilo e a arquitetura existentes, evite edições não relacionadas, mostre um resumo dos arquivos alterados e rode testes relevantes se disponíveis. Se o alvo da alteração estiver ambíguo, faça uma pergunta de esclarecimento antes de modificar arquivos.",
            "architecture": "Analise a arquitetura relevante com cuidado, considerando tradeoffs, escalabilidade, manutenibilidade, riscos e caminhos incrementais. Não faça alterações destrutivas. Se faltarem requisitos ou contexto, explicite as premissas e faça perguntas de esclarecimento antes de recomendar mudanças amplas.",
            "summarize": "Resuma o repositório com base no contexto disponível, incluindo estrutura principal, propósito provável, estado atual do git e pontos incertos. Não invente detalhes nem modifique arquivos. Se o pedido for ambíguo, diga quais informações adicionais ajudariam.",
            "plan": "Transforme o pedido em um plano concreto para este repositório. Identifique objetivo, arquivos ou módulos prováveis, etapas pequenas e seguras, riscos, testes relevantes e perguntas em aberto. Não implemente nada sem confirmação explícita.",
        }
        refined = templates.get(workflow_guess, templates["plan"])
        refined = f"Objetivo do usuário: {raw_input.strip()}\n\n{refined}"
        if ambiguous:
            refined += " O pedido original é ambíguo; antes de agir, confirme a intenção específica e quais arquivos, páginas ou módulos devem ser alterados."
        return truncate(refined, max_output_chars)

    templates = {
        "review": "Review the current git diff, git status, and relevant repository context. Look for bugs, regressions, security issues, performance issues, and architectural inconsistencies. Do not modify files unless explicitly asked. Return prioritized findings with file references when possible, impact, suggested fixes, and open questions.",
        "debug": "Run only configured safe diagnostics, inspect failing test or error output, identify the root cause, propose the minimal safe fix, avoid unrelated changes, and rerun relevant tests if available. Ask for confirmation before destructive actions or broad changes.",
        "implement": "Using the current repository context, identify the intended change and implement the smallest safe change. Preserve existing style and architecture, avoid unrelated edits, show a summary of files changed, and run relevant tests if available. If the target change is ambiguous, ask a clarifying question before modifying files.",
        "architecture": "Analyze the relevant architecture carefully, considering tradeoffs, scalability, maintainability, risks, and incremental migration paths. Do not make destructive changes. If requirements or context are missing, state assumptions explicitly and ask clarifying questions before recommending broad changes.",
        "summarize": "Summarize the repository from the available context, including main structure, likely purpose, current git state, and uncertainties. Do not invent details or modify files. If the request is ambiguous, state what additional information would help.",
        "plan": "Turn the request into a concrete plan for this repository. Identify the goal, likely files or modules, small safe steps, risks, relevant tests, and open questions. Do not implement anything without explicit confirmation.",
    }
    refined = templates.get(workflow_guess, templates["plan"])
    refined = f"User objective: {raw_input.strip()}\n\n{refined}"
    if ambiguous:
        refined += " The original request is ambiguous; before acting, confirm the specific intent and which files, pages, or modules should be changed."
    return truncate(refined, max_output_chars)


def confirm_refined_prompt(mode: str, require_confirmation: bool) -> bool:
    if os.environ.get("AIMUX_EMBEDDED_NATIVE") == "1" and os.environ.get("AIMUX_TUI_INPUT_BRIDGE") != "1":
        return True
    if mode == "auto" and not require_confirmation:
        return True
    default_yes = mode != "strict"
    suffix = "[Y/n]" if default_yes else "[y/N]"
    try:
        answer = input(f"Use refined prompt? {suffix} ").strip().lower()
    except EOFError:
        return default_yes
    if not answer:
        return default_yes
    return answer in {"y", "yes"}


def edit_in_editor(initial_text: str, suffix: str = ".md") -> str:
    editor = os.environ.get("EDITOR") or os.environ.get("VISUAL") or "nano"
    with tempfile.NamedTemporaryFile(mode="w", suffix=suffix, delete=False, encoding="utf-8") as f:
        f.write(initial_text)
        tmp_path = f.name
    try:
        subprocess.run([editor, tmp_path], check=False)
        with open(tmp_path, "r", encoding="utf-8") as f:
            return f.read()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def decide_refined_use(
    refinement: RefinementResult,
    mode: str,
    renderer: "TerminalRenderer | None" = None,
    regenerate=None,
) -> tuple[str, bool, str]:
    """Return (effective_task, used_refined, final_refined). May re-call refiner via regenerate()."""
    if mode == "off":
        return refinement.raw_input, False, refinement.refined_prompt
    if os.environ.get("AIMUX_EMBEDDED_NATIVE") == "1" and os.environ.get("AIMUX_TUI_INPUT_BRIDGE") != "1":
        return refinement.refined_prompt, True, refinement.refined_prompt
    if mode == "auto":
        return refinement.refined_prompt, True, refinement.refined_prompt
    refined = refinement.refined_prompt
    default_yes = mode != "strict"
    while True:
        suffix = "[Y/n/e/r]" if default_yes else "[y/N/e/r]"
        try:
            answer = input(f"Use this refined prompt? {suffix} ").strip().lower()
        except EOFError:
            return (refined if default_yes else refinement.raw_input), default_yes, refined
        if not answer:
            answer = "y" if default_yes else "n"
        if answer in {"y", "yes"}:
            return refined, True, refined
        if answer in {"n", "no"}:
            return refinement.raw_input, False, refined
        if answer in {"e", "edit"}:
            edited = edit_in_editor(refined).strip()
            if edited:
                refined = edited
                if renderer:
                    renderer.info("Updated refined prompt (edited).")
                    renderer.section("Refined Prompt (edited)", refined.splitlines(), "prompt")
            continue
        if answer in {"r", "regen", "regenerate"}:
            if regenerate is None:
                if renderer:
                    renderer.warning("Regenerate not available in this context.")
                continue
            new_refinement = regenerate()
            if new_refinement and new_refinement.refined_prompt:
                refined = new_refinement.refined_prompt
                if renderer:
                    renderer.section(
                        f"Refined Prompt (regenerated via {new_refinement.refiner_model_id or '?'})",
                        refined.splitlines(),
                        "prompt",
                    )
            continue
        if renderer:
            renderer.warning("Answer with y/n/e/r.")


def refine_task(
    config: dict[str, Any],
    raw_input: str,
    workflow_guess: str,
    run_dir: Path,
    override_mode: str | None = None,
    renderer: "TerminalRenderer | None" = None,
) -> RefinementResult:
    refine_cfg = refinement_config(config, override_mode)
    mode = refine_cfg["mode"]
    if mode == "off":
        return RefinementResult(raw_input, workflow_guess, raw_input, raw_input, False, mode, None, None, "off")

    max_input_chars = int(refine_cfg.get("max_input_chars", 4000))
    max_output_chars = int(refine_cfg.get("max_output_chars", 6000))
    clipped_input = truncate(raw_input, max_input_chars)
    language = output_language(clipped_input, str(refine_cfg.get("refinement_output_language", "preserve")))
    metadata = refiner_metadata(workflow_guess)
    refiner_prompt = render_refiner_prompt(clipped_input, workflow_guess, metadata, language, max_output_chars)
    (run_dir / "refiner_prompt.txt").write_text(refiner_prompt, encoding="utf-8")

    refiner_model = select_refiner_model(config, refine_cfg)
    method = "local"
    failure = None
    refined: str | None = None
    try:
        refined = run_external_refiner(
            config,
            run_dir,
            refiner_prompt,
            clipped_input,
            workflow_guess,
            refiner_model,
            max_output_chars,
        )
        if refined:
            method = "external"
        elif refiner_model is not None:
            llm_output = _mono.run_one_shot_model(config, refiner_model, refiner_prompt, timeout_seconds=60)
            if llm_output:
                refined = truncate(llm_output, max_output_chars)
                method = "llm"
        if not refined:
            refined = local_refine(clipped_input, workflow_guess, language, max_output_chars)
            method = "local"
    except Exception as exc:
        failure = str(exc)
        if not bool(refine_cfg.get("fallback_to_original", True)):
            raise RuntimeError(f"Prompt refinement failed: {failure}") from exc
        if renderer:
            renderer.warning(f"Prompt refinement failed; using original input: {failure}")
        refined = clipped_input
        method = "failed_fallback"

    return RefinementResult(
        raw_input=raw_input,
        workflow_guess=workflow_guess,
        effective_task=refined,
        refined_prompt=refined,
        used_refined=True,
        mode=mode,
        refiner_model_id=refiner_model.id if refiner_model else None,
        refiner_provider=refiner_model.provider if refiner_model else None,
        method=method,
        failure=failure,
    )


__all__ = [
    "confirm_refined_prompt",
    "decide_refined_use",
    "detect_language",
    "detected_project_type",
    "edit_in_editor",
    "git_branch",
    "local_refine",
    "output_language",
    "previous_session_summary",
    "refine_task",
    "refiner_metadata",
    "render_refiner_prompt",
    "run_external_refiner",
    "select_refiner_model",
]
