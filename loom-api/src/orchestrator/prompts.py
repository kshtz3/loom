"""Prompts sent to worker agents. They carry no secrets."""
from models.project import Project
from models.work import Task
from services import scope

GIT_GUARD = ("Other agents work in this repository at the same time. Do not run git commit, "
             "git push, git checkout, git reset, git stash, git clean or git rebase, and never "
             "revert or rewrite changes you did not make.")


def _rules(project: Project) -> str:
    rules = "\n".join(f"- {r}" for r in project.quality_rules or [])
    return rules or "- Follow the repository's own conventions."


def _criteria(task: Task) -> str:
    return "\n".join(f"- {c}" for c in task.acceptance or []) or "- (none declared)"


def implement_prompt(project: Project, task: Task) -> str:
    paths = ", ".join(scope.effective_touches(task.touches or [], task.component)) or "(repository root)"
    feedback = (f"\nPrevious review feedback to address:\n{task.review_notes}\n"
                if task.review_notes else "")
    return f"""You are a Loom worker agent on project "{project.name}" (repository root: {project.root_path}).

TASK {task.id}: {task.title}
Component: {task.component or 'root'}

{task.description}

Acceptance criteria:
{_criteria(task)}
{feedback}
Scope:
- Only create or modify files under: {paths}. You may read any file.
- If .agents/RULES.md exists, read it before editing and follow it.
- {GIT_GUARD}

Quality rules:
{_rules(project)}

Work carefully, verify your change with the most relevant tests or checks you can run, then end with a
short report: files changed, what you did, how you verified it, and anything left unresolved."""


def review_prompt(project: Project, task: Task) -> str:
    paths = " ".join(scope.effective_touches(task.touches or [], task.component)) or "."
    return f"""You are an independent reviewer for project "{project.name}" (repository root: {project.root_path}).
Do NOT modify, create or delete any file. Review only.

TASK {task.id}: {task.title}
{task.description}

Acceptance criteria:
{_criteria(task)}

Quality rules:
{_rules(project)}

Implementer's report:
{(task.result or '(no report)')[:4000]}

Steps:
1. Run: git status --short -- {paths}
2. Run: git diff -- {paths}
3. Read the changed files and check every acceptance criterion and quality rule.
4. Search the changed files for em-dash or en-dash characters.

Your final line must be exactly one of:
VERDICT: APPROVE
VERDICT: CHANGES: <specific fixes required>"""
