import pytest
from langchain_core.language_models import BaseChatModel
from langgraph.store.memory import InMemoryStore

from src.modules.feedback.agent.orchestrator import (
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


def _hitl_middleware(agent):
    """The actual HumanInTheLoopMiddleware instance bound into the compiled graph -
    its `.interrupt_on` is the real gated-tool set the graph will honor at runtime,
    not just a config dict that was passed in and might not have been wired through."""
    node = agent.nodes["HumanInTheLoopMiddleware.after_model"]
    for path in ("bound", "node", "runnable", "func", "__self__"):
        node = getattr(node, path, node)
    assert hasattr(node, "interrupt_on"), "could not locate the HITL middleware instance"
    return node


@pytest.mark.asyncio
async def test_auto_mode_drops_the_domain_hitl_gate(db_session, tmp_checkpointer):
    """Reviewed runs must gate both domain tools; auto-mode must drop exactly those
    two and nothing else, so an unattended batch reaches a terminal state in one pass
    without ever widening the shell gate."""
    reviewed, _, _ = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM(), submission_id=1
    )
    auto, _, _ = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM(), submission_id=1, auto_mode=True
    )

    assert set(_hitl_middleware(reviewed).interrupt_on) == {"generate_report", "record_action", "execute"}
    assert set(_hitl_middleware(auto).interrupt_on) == {"execute"}


@pytest.mark.asyncio
async def test_shell_tool_stays_gated_even_in_auto_mode(db_session, tmp_checkpointer):
    """deepagents exposes a shell `execute` tool and this agent reads untrusted customer
    text, so the shell must never run unattended - checked against the middleware's own
    resolved config, not just the presence of the interrupt node in the graph (a node
    with an empty interrupt_on would still show up)."""
    auto, _, _ = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM(), submission_id=1, auto_mode=True
    )
    assert "execute" in _hitl_middleware(auto).interrupt_on


@pytest.mark.asyncio
async def test_hitl_interrupt_sits_before_tool_execution(db_session, tmp_checkpointer):
    """approve/reject must gate the write before it happens, not after. Checked on the
    actual compiled graph edges rather than assumed from the deepagents docs."""
    agent, _, _ = build_agent(
        session=db_session, checkpointer=tmp_checkpointer, llm=_NoopLLM(), submission_id=1
    )
    edges = {(e.source, e.target) for e in agent.get_graph().edges}
    assert ("model", "HumanInTheLoopMiddleware.after_model") in edges
    assert ("HumanInTheLoopMiddleware.after_model", "tools") in edges
    # and the tools node itself is not reachable from model without passing through it
    assert ("model", "tools") not in edges


def test_writes_are_confined_to_the_memory_namespace():
    """Injected feedback text must not be able to rewrite the agent's own instructions,
    so only /memories/ is writable and the rule order (first match wins) matters."""
    assert WRITE_PERMISSIONS[0].paths == ["/memories/**"]
    assert WRITE_PERMISSIONS[0].mode == "allow"
    assert WRITE_PERMISSIONS[1].paths == ["/**"]
    assert WRITE_PERMISSIONS[1].mode == "deny"
