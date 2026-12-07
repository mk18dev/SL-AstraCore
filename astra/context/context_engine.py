from typing import Callable

from astra.core.logger import get_logger
from astra.core.lifecycle import Lifecycle
from astra.context.task_analyzer import TaskAnalyzer
from astra.context.graph_query import GraphQuery
from astra.context.ranking import Ranking
from astra.context.token_budget import TokenBudget
from astra.context.strategy_engine import StrategyEngine
from astra.context.context_selector import ContextSelector

logger = get_logger("astra.context.context_engine")


class ContextEngine:
    def __init__(
        self,
        knowledge_graph,
        document_frequency=None,
        files_indexed=None,
        model: str | None = None,
    ):
        self._kg = knowledge_graph
        self._task_analyzer = TaskAnalyzer()
        self._graph_query = GraphQuery(knowledge_graph)
        self._ranking = Ranking(
            knowledge_graph,
            document_frequency=document_frequency,
            files_indexed=files_indexed,
        )
        self._token_budget = TokenBudget(model=model)
        self._strategy_engine = StrategyEngine()
        self._selector = ContextSelector(self._graph_query, self._ranking)
        self._lifecycle = Lifecycle()

    def set_budget(self, budget: int) -> None:
        """Set the pack budget from a public method, not a private attribute."""
        self._token_budget.set_budget(budget)

    @property
    def counter_name(self) -> str:
        """Name of the counter behind token_estimate, for pack metadata."""
        return self._token_budget.counter_name

    @property
    def token_counter(self) -> Callable[[str], int]:
        """The counter itself, for sizing text the budget will later charge."""
        return self._token_budget.count

    def carried_over_frequencies(self):
        """Document frequencies computed or reused by this pack build."""
        return self._ranking.carried_over()

    def build_pack(self, task_text):
        logger.info("Phase 4 started: context building for '%s'", task_text[:60])
        self._lifecycle.advance("reading")

        task_analysis = self._task_analyzer.analyze(task_text)
        logger.info(
            "Task: type=%s domain=%s keywords=%d confidence=%.2f",
            task_analysis.task_type.value,
            task_analysis.affected_domain,
            len(task_analysis.keywords),
            task_analysis.confidence,
        )

        self._lifecycle.advance("parsing")
        strategy = self._strategy_engine.get_strategy(task_analysis.task_type)()
        # The strategy's max_nodes is a per-task-type opinion sized for a default
        # budget. A caller who asks for 32k tokens should get more than 25 nodes,
        # and one who asks for 2k should get fewer — otherwise the budget is a
        # number the pack reports but never uses.
        budget = self._token_budget.budget if self._token_budget else 0
        if budget:
            # ~250 tokens a node: a file's head plus a function body. Below that
            # the per-node snippet is cut to nothing and the pack is mostly
            # names, which is the 26%-of-nodes-carry-source shape this replaced.
            strategy = dict(strategy)
            strategy["max_nodes"] = max(12, min(120, budget // 300))
        logger.info(
            "Strategy: %s (max_nodes=%d, budget=%d)",
            task_analysis.task_type.value,
            strategy["max_nodes"],
            budget,
        )

        self._lifecycle.advance("semantic_tagging")
        pack, deps, risks = self._selector.select(task_analysis, strategy)
        self._enforce_token_budget(pack)

        self._lifecycle.advance("index_output")
        self._validate(pack)

        self._lifecycle.advance("complete")
        logger.info(
            "Phase 4 complete: nodes=%d files=%d concepts=%d conflicts=%d tokens=%d",
            len(pack.relevant_nodes),
            len(pack.required_files),
            len(pack.relevant_concepts),
            len(pack.conflicts_to_watch),
            pack.token_estimate,
        )

        return task_analysis, pack, deps, risks

    def _enforce_token_budget(self, pack):
        budget = self._token_budget
        # Budget state is per-pack: without this reset a long-lived engine
        # instance accumulates used across calls until packs silently starve.
        budget.reset()

        seeds = set(pack.metadata.get("seed_ids", ()))
        kept = []
        dropped = False
        # Preserve seed priority, but never let a seed exceed the hard budget.
        # Continue after an oversized node: a later, smaller node may still fit.
        # The selector stores the score as "relevance"; reading only
        # "relevance_score" silently gave every non-seed 0.0, so the budget
        # kept whichever node happened to come first.
        ordered = sorted(
            pack.relevant_nodes,
            key=lambda node: (
                node["id"] not in seeds,
                -float(node.get("relevance", node.get("relevance_score", 0.0))),
            ),
        )
        for node in ordered:
            text = f"{node['id']} {node['label']} {node['type']}"
            if budget.can_fit(text):
                budget.reserve(node["id"], text)
                kept.append(node)
            else:
                dropped = True
        if dropped:
            logger.info(
                "Token budget: dropped %d node(s) that did not fit",
                len(pack.relevant_nodes) - len(kept),
            )
        pack.relevant_nodes = kept
        pack.required_files = (
            [
                f
                for f in pack.required_files
                if any(n.get("file_path") == f or f in n.get("file_path", "") for n in kept)
            ]
            if kept
            else []
        )
        pack.token_estimate = budget.used

    def _estimate_tokens(self, pack):
        self._token_budget.reset()
        for node in pack.relevant_nodes:
            text = f"{node['id']} {node['label']} {node['type']}"
            self._token_budget.reserve(node["id"], text, force=True)
        for f in pack.required_files:
            self._token_budget.reserve(f, f, force=True)
        for c in pack.critical_dependencies:
            self._token_budget.reserve(str(c), str(c), force=True)
        return self._token_budget.used

    def _validate(self, pack):
        seen = set()
        deduped = []
        for node in pack.relevant_nodes:
            if node["id"] not in seen:
                seen.add(node["id"])
                deduped.append(node)
        pack.relevant_nodes = deduped
        pack.required_files = sorted(set(pack.required_files))
        pack.relevant_concepts = list(set(pack.relevant_concepts))
        pack.conflicts_to_watch = list(set(pack.conflicts_to_watch))
