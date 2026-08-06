from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.config.settings import settings
from src.modules.feedback import crud
from src.modules.feedback.agent.orchestrator import build_agent

try:
    # ponytail: langfuse==2.60.10's langchain integration imports `langchain.callbacks.base`,
    # which was removed in the langchain v1.x rewrite that deepagents now requires
    # (langchain>=1.3.14,<2.0.0). No version of langfuse 2.x and deepagents 0.7.x can both
    # satisfy this import in the same environment. Degrade to no tracing rather than crash
    # every submission; revisit once langfuse ships a v1-langchain-compatible callback (or
    # a v3 SDK migration is done deliberately).
    from langfuse.callback import CallbackHandler
except ImportError:
    CallbackHandler = None


class FeedbackService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def submit(self, customer_id: int | None, channel: str, text: str) -> dict:
        submission = await crud.create_feedback_submission(self.session, customer_id, channel, text)
        agent, captured_reports = build_agent(session=self.session)
        callbacks = []
        if CallbackHandler is not None:
            callbacks.append(
                CallbackHandler(
                    public_key=settings.langfuse_public_key,
                    secret_key=settings.langfuse_secret_key,
                    host=settings.langfuse_host,
                    trace_name=f"feedback-{submission.id}",
                    session_id=str(submission.id),
                )
            )
        await agent.ainvoke({"messages": text}, config={"callbacks": callbacks})

        if not captured_reports:
            raise ValueError("agent did not produce a report")
        report_dict = captured_reports[-1]

        await crud.update_feedback_submission(
            self.session,
            submission,
            classification={"category": report_dict["category"], "urgency": report_dict["urgency"]},
            report=report_dict,
            status="awaiting_review",
        )
        return {"id": submission.id, "report": report_dict}

    async def get(self, submission_id: int) -> dict | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        return {"id": submission.id, "report": submission.report, "status": submission.status}

    async def review(self, submission_id: int, decision: str) -> dict | None:
        submission = await crud.get_feedback_submission(self.session, submission_id)
        if submission is None:
            return None
        submission.status = decision
        await self.session.commit()
        return {"id": submission.id, "status": submission.status}
