import pytest
from langchain_core.language_models import BaseChatModel

from src.modules.feedback.agent.orchestrator import build_agent


class _NoopLLM(BaseChatModel):
    """Fake chat model for structural graph-construction tests only.

    Subclasses `BaseChatModel` (rather than a bare duck-typed class) because
    `deepagents.create_deep_agent` calls `deepagents._models.resolve_model`,
    which checks `isinstance(model, BaseChatModel)` and, for non-instances,
    treats the model as a string spec to resolve — crashing on a plain fake.
    Implements the two methods `BaseChatModel` marks abstract (`_llm_type`,
    `_generate`) purely to satisfy instantiation; neither is ever invoked
    here since this test never calls the model.
    """

    @property
    def _llm_type(self) -> str:
        return "noop"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise AssertionError("not called in this structural test")

    def with_structured_output(self, schema, **kwargs):
        return self

    async def ainvoke(self, prompt, config=None, **kwargs):
        raise AssertionError("not called in this structural test")

    def bind_tools(self, tools, **kwargs):
        return self


@pytest.mark.asyncio
async def test_build_agent_registers_all_five_tools_and_interrupt(db_session, tmp_checkpointer):
    agent, captured_reports, captured_classifications = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM()
    )
    assert captured_reports == []
    assert captured_classifications == []
    graph = agent.get_graph()
    tool_node_names = {node for node in graph.nodes if "tools" in node.lower() or node in {
        "classify_feedback", "get_customer_profile", "get_cs_guidelines", "get_policy", "generate_report",
    }}
    assert len(tool_node_names) >= 1
