"""Recipes: the ordered steps that make up a piece of agent work.

A recipe is code, not a row. Each step names an engine it calls, and the engine
call is a Python function — a firm-authored visual builder is a later feature
and would generate these, not replace them.

Ordering follows the practice, not convenience: what the matter is, then what
has happened, then whether the claim is still alive, then what is due, then
what is missing. A deterministic step never depends on an AI step, so the
report keeps its spine when no model is configured.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.models.agent import AgentRecipe, AgentStepKind
from app.models.ai import AITaskType


@dataclass(frozen=True)
class StepSpec:
    key: str
    label: str
    kind: AgentStepKind
    #: AI steps only. The existing task type that does the work.
    task_type: AITaskType | None = None
    #: AI steps only. A string.Template rendered with the matter's memory to
    #: form the prompt. Placeholders use $name so an unexpected brace in a
    #: matter title cannot break rendering.
    query_template: str | None = None
    #: AI steps only. Deterministic tools the model may call for arithmetic;
    #: names resolve against the AI tool registry. The engine computes, the
    #: model summarises.
    tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class RecipeSpec:
    recipe: AgentRecipe
    title: str
    description: str
    steps: tuple[StepSpec, ...]

    @property
    def deterministic_step_count(self) -> int:
        return sum(1 for step in self.steps if step.kind is AgentStepKind.DETERMINISTIC)


HEARING_PREP = RecipeSpec(
    recipe=AgentRecipe.HEARING_PREP,
    title="Prepare for hearing",
    description=(
        "Assembles what a junior would put in front of the senior before a hearing: "
        "the matter, its procedural history, whether limitation still holds, what is "
        "due, and what is missing from the file."
    ),
    steps=(
        StepSpec(
            key="matter_brief",
            label="Matter and parties",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="procedural_history",
            label="Procedural history",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="limitation",
            label="Limitation position",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="upcoming",
            label="What is due",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="gaps",
            label="Gaps and unresolved contradictions",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="issues",
            label="Legal issues in play",
            kind=AgentStepKind.AI,
            task_type=AITaskType.ISSUE_SPOTTING,
            query_template=(
                "Identify the legal issues in play for the hearing in this matter. "
                "Matter: $matter_title. Issues already recorded: $issues. "
                "Open questions: $open_questions."
            ),
        ),
        StepSpec(
            key="counterarguments",
            label="What the other side will say",
            kind=AgentStepKind.AI,
            task_type=AITaskType.COUNTERARGUMENT,
            query_template=(
                "Set out the arguments the opposite party is most likely to make at the "
                "hearing in this matter, and how each should be answered. "
                "Matter: $matter_title. Unresolved contradictions: $contradictions."
            ),
        ),
        StepSpec(
            key="hearing_note",
            label="Hearing note",
            kind=AgentStepKind.AI,
            task_type=AITaskType.MATTER_SUMMARY,
            query_template=(
                "Write a hearing note a senior can read in ninety seconds for this matter. "
                "Lead with what is being asked of the court today. "
                "Matter: $matter_title. Strategy on file: $strategy. "
                "You may call the limitation_period, legal_deadline, claim_interest and "
                "court_fee tools for any arithmetic the note needs; the engines are "
                "authoritative and you only summarise their output."
            ),
            tools=("limitation_period", "legal_deadline", "claim_interest", "court_fee"),
        ),
    ),
)


MATTER_REVIEW = RecipeSpec(
    recipe=AgentRecipe.MATTER_REVIEW,
    title="Review the matter file",
    description=(
        "A full-file review: what the court has ordered, what applications are "
        "pending, what law the file rests on, the authorities tied to each issue, "
        "what the other side will cite against us, and what submissions could be "
        "drafted next."
    ),
    steps=(
        StepSpec(key="matter_brief", label="Matter and parties", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="procedural_history", label="Procedural history", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="latest_orders", label="Latest court orders", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="pending_applications", label="Pending applications", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="limitation", label="Limitation position", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="upcoming", label="What is due", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="gaps", label="Gaps and unresolved contradictions", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="standing", label="Where the file stands weakest", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(key="authorities_bundle", label="Authorities tied to each issue", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(
            key="relevant_law",
            label="The law in play",
            kind=AgentStepKind.AI,
            task_type=AITaskType.RESEARCH_SYNTHESIS,
            query_template=(
                "Identify the statutes, sections and leading judgments the matter's "
                "issues turn on, and state what each is usually cited for. "
                "Matter: $matter_title. Issues already recorded: $issues. "
                "Grounded only in the supplied corpus sources; where the corpus "
                "does not cover a point, say so rather than inventing an authority."
            ),
            tools=("limitation_period", "legal_deadline", "claim_interest", "court_fee"),
        ),
        StepSpec(
            key="adverse_authorities",
            label="Authorities the other side will cite",
            kind=AgentStepKind.AI,
            task_type=AITaskType.RESEARCH_SYNTHESIS,
            query_template=(
                "Search for authorities a court would be likely to cite AGAINST the "
                "matter's position on each recorded issue — the adverse precedent. "
                "For each, give the point it stands for and the answer or "
                "distinction the file can make. "
                "Matter: $matter_title. Issues: $issues. Contradictions: $contradictions. "
                "Where a point turns on a period, limitation or money figure, "
                "compute it with the supplied tools rather than estimating."
            ),
            tools=("limitation_period", "legal_deadline", "claim_interest", "court_fee"),
        ),
        StepSpec(
            key="draft_submissions",
            label="Submissions that could be drafted next",
            kind=AgentStepKind.AI,
            task_type=AITaskType.CUSTOM_DRAFTING,
            query_template=(
                "Propose the next written submissions or applications this file is "
                "ready for — for example written submissions, an application to "
                "amend, a reply — with the sections such a draft would need and the "
                "facts each would draw on. Do not draft the full text; give the "
                "plan a lawyer would approve. "
                "Matter: $matter_title. Strategy: $strategy."
            ),
        ),
    ),
)


ATTACK_MY_CASE = RecipeSpec(
    recipe=AgentRecipe.ATTACK_MY_CASE,
    title="Attack my case",
    description=(
        "Builds the brief against this matter: which issues stand weakly on the file, "
        "what the other side will argue, and how each attack should be answered. "
        "Use it before settlement discussions, or to decide what to fix first."
    ),
    steps=(
        StepSpec(
            key="matter_brief",
            label="Matter and parties",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="limitation",
            label="Limitation position",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="standing",
            label="Where the file stands weakest",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="adverse_authorities",
            label="Authorities the other side will cite",
            kind=AgentStepKind.AI,
            task_type=AITaskType.RESEARCH_SYNTHESIS,
            query_template=(
                "Search for authorities a court would be likely to cite AGAINST the "
                "matter's position on each recorded issue — the adverse precedent. "
                "For each, give the point it stands for and the answer or "
                "distinction the file can make. "
                "Matter: $matter_title. Issues: $issues. Contradictions: $contradictions."
            ),
        ),
        StepSpec(
            key="counterarguments",
            label="What the other side will say",
            kind=AgentStepKind.AI,
            task_type=AITaskType.COUNTERARGUMENT,
            query_template=(
                "Set out the arguments the opposite party is most likely to make against "
                "this matter, grounded only in the supplied record and authorities, and "
                "what evidence or authority would answer each. "
                "Matter: $matter_title. Issues already recorded: $issues. "
                "Open questions: $open_questions. Unresolved contradictions: $contradictions."
            ),
        ),
        StepSpec(
            key="attack_note",
            label="The case against us",
            kind=AgentStepKind.AI,
            task_type=AITaskType.MATTER_SUMMARY,
            query_template=(
                "Write the other side's brief against this matter as a senior could read it "
                "in ninety seconds: the strongest attacks, the weakest answers on the file, "
                "and what would change the picture. Attack on four vectors and no further: "
                "(1) jurisdiction and maintainability, (2) limitation and delay, "
                "(3) the substance of each issue, and (4) evidence, proof and admissibility. "
                "Then rank the opponent's ten strongest arguments, each with the single "
                "recommended response. "
                "Matter: $matter_title. Strategy on file: $strategy. "
                "You may call the limitation_period, legal_deadline, claim_interest and "
                "court_fee tools for any arithmetic; the engines are authoritative and you "
                "only summarise their output."
            ),
            tools=("limitation_period", "legal_deadline", "claim_interest", "court_fee"),
        ),
        StepSpec(
            key="authorities_bundle",
            label="Authorities we can defend with",
            kind=AgentStepKind.DETERMINISTIC,
        ),
    ),
)


MACT_RECOVERY = RecipeSpec(
    recipe=AgentRecipe.MACT_RECOVERY,
    title="Motor accident claim (MACT)",
    description=(
        "The claims brief for a motor-accident matter under the Motor Vehicles "
        "Act, 1988: the medical timeline, missing bills, the damages ledger, "
        "limitation, the law of s.166/s.140/s.163A, and what the insurer will "
        "argue. Run it before a claims petition is filed."
    ),
    steps=(
        StepSpec(key="matter_brief", label="Matter and parties", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(
            key="medical_chronology",
            label="Medical chronology",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="medical_gaps",
            label="Missing medical records",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(
            key="damages_ledger",
            label="Damages ledger",
            kind=AgentStepKind.DETERMINISTIC,
        ),
        StepSpec(key="limitation", label="Limitation position", kind=AgentStepKind.DETERMINISTIC),
        StepSpec(
            key="relevant_law",
            label="The law in play",
            kind=AgentStepKind.AI,
            task_type=AITaskType.RESEARCH_SYNTHESIS,
            query_template=(
                "Identify the provisions of the Motor Vehicles Act 1988 this claim "
                "turns on — s.166 (claims petition), s.140 (no-fault liability), "
                "s.163A (structured formula compensation) and the Second Schedule — "
                "plus the leading judgments on computation. For each, state what it "
                "is usually cited for and what the file must show to rely on it. "
                "Matter: $matter_title. Issues already recorded: $issues. "
                "Where a point turns on a period, limitation or money figure, "
                "compute it with the supplied tools rather than estimating. For "
                "the s.166(3) six-month window, call the limitation_period tool "
                "with trigger_date = the accident date recorded in the issue, "
                "period_value = 6, period_unit = months; do not compute the "
                "deadline yourself. Quote the engine's final_expiry_date exactly. "
                "Grounded only in the supplied corpus sources; where the corpus does "
                "not cover a point, say so rather than inventing an authority."
            ),
            tools=("limitation_period", "legal_deadline", "claim_interest", "court_fee"),
        ),
        StepSpec(
            key="counterarguments",
            label="What the insurer will argue",
            kind=AgentStepKind.AI,
            task_type=AITaskType.COUNTERARGUMENT,
            query_template=(
                "Set out the arguments the insurer is most likely to make against this "
                "claim — contributory negligence, pre-existing condition, inflated "
                "bills, absence of documents, disability percentage — and how the "
                "file should answer each. "
                "Matter: $matter_title. Contradictions: $contradictions. "
                "Open questions: $open_questions. "
                "Where an argument turns on a date or amount, compute the figure "
                "with the supplied tools (limitation_period, legal_deadline, "
                "claim_interest, court_fee) and quote the engine's output exactly."
            ),
        ),
        StepSpec(
            key="draft_submissions",
            label="Claims petition plan",
            kind=AgentStepKind.AI,
            task_type=AITaskType.CUSTOM_DRAFTING,
            query_template=(
                "Plan the claims petition under s.166 of the Motor Vehicles Act for "
                "this matter: the parties, the accident and injury narrative, the "
                "heads of damages with the figures the ledger supports, and the "
                "documents to annex. Do not draft the full text; give the plan a "
                "lawyer would approve. "
                "Matter: $matter_title. Strategy: $strategy."
            ),
        ),
    ),
)


RECIPES: dict[AgentRecipe, RecipeSpec] = {
    AgentRecipe.HEARING_PREP: HEARING_PREP,
    AgentRecipe.ATTACK_MY_CASE: ATTACK_MY_CASE,
    AgentRecipe.MATTER_REVIEW: MATTER_REVIEW,
    AgentRecipe.MACT_RECOVERY: MACT_RECOVERY,
}


def get_recipe(recipe: AgentRecipe) -> RecipeSpec:
    return RECIPES[recipe]
