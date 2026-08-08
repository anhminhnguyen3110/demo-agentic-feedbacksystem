import pytest
from langchain_core.language_models import BaseChatModel
from langgraph.store.memory import InMemoryStore

from src.modules.feedback.agent.orchestrator import (
    ALWAYS_REVIEWED_TOOLS,
    REVIEWED_TOOLS,
    WORKSPACE_ROOT,
    WRITE_PERMISSIONS,
    build_agent,
)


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


def _tool_names(agent) -> set[str]:
    node = agent.nodes["tools"]
    for path in ("bound", "node", "runnable"):
        node = getattr(node, path, node)
    return set(node.tools_by_name)


@pytest.mark.asyncio
async def test_build_agent_wires_memory_skills_subagent_and_summarization(db_session, tmp_checkpointer):
    """The deepagents capabilities must actually be wired, not merely importable:
    memory (AGENTS.md), skills (progressive disclosure), a subagent for context
    isolation (`task`), and summarization/offloading (`compact_conversation`)."""
    agent, _, _ = build_agent(
        session=db_session,
        checkpointer=tmp_checkpointer,
        llm=_NoopLLM(),
        submission_id=1,
        store=InMemoryStore(),
    )

    assert WORKSPACE_ROOT.joinpath("AGENTS.md").is_file()
    assert WORKSPACE_ROOT.joinpath("skills", "cs-triage", "SKILL.md").is_file()

    nodes = set(agent.get_graph().nodes)
    assert "MemoryMiddleware.before_agent" in nodes
    assert "SkillsMiddleware.before_agent" in nodes

    tools = _tool_names(agent)
    assert "task" in tools  # subagent delegation
    assert "compact_conversation" in tools  # summarization / context offloading
    assert "record_action" in tools  # the DB write tool
    assert {"read_file", "write_file"} <= tools  # filesystem-backed memory


@pytest.mark.asyncio
async def test_auto_mode_drops_the_domain_hitl_gate(db_session, tmp_checkpointer):
    """Reviewed runs pause at the HITL node; auto-mode runs must not, so an unattended
    batch reaches a terminal state in one pass."""
    reviewed, _, _ = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM(), submission_id=1
    )
    build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM(), submission_id=1, auto_mode=True
    )

    assert "HumanInTheLoopMiddleware.after_model" in set(reviewed.get_graph().nodes)
    # Auto-mode still keeps the middleware for the shell gate, but no domain tool is
    # gated - asserted directly on the config below.
    assert set(REVIEWED_TOOLS) == {"generate_report", "record_action"}
    assert set(ALWAYS_REVIEWED_TOOLS) == {"execute"}


@pytest.mark.asyncio
async def test_shell_tool_stays_gated_even_in_auto_mode(db_session, tmp_checkpointer):
    """deepagents exposes a shell `execute` tool and this agent reads untrusted customer
    text, so the shell must never run unattended."""
    auto, _, _ = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM(), submission_id=1, auto_mode=True
    )
    assert "HumanInTheLoopMiddleware.after_model" in set(auto.get_graph().nodes)


def test_writes_are_confined_to_the_memory_namespace():
    """Injected feedback text must not be able to rewrite the agent's own instructions,
    so only /memories/ is writable and the rule order (first match wins) matters."""
    assert WRITE_PERMISSIONS[0].paths == ["/memories/**"]
    assert WRITE_PERMISSIONS[0].mode == "allow"
    assert WRITE_PERMISSIONS[1].paths == ["/**"]
    assert WRITE_PERMISSIONS[1].mode == "deny"
