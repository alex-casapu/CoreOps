from agno.agent import Agent
from agno.db.sqlite import SqliteDb
from agno.models.openrouter import OpenRouter

db = SqliteDb(db_file="agno.db")
_agents: dict[int, Agent] = {}


def _get_agent(user_id: int) -> Agent:
    if user_id not in _agents:
        _agents[user_id] = Agent(
            model=OpenRouter(id="openai/gpt-4o-mini"),
            db=db,
            session_id=str(user_id),
            add_history_to_context=True,
            update_memory_on_run=True,
        )
    return _agents[user_id]


async def process_message(user_id: int, text: str) -> str:
    run = await _get_agent(user_id).arun(text)
    return run.content
