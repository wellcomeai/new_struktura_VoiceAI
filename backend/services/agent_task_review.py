"""Граница задач, которые владелец подтверждает после включения агента."""

from datetime import timezone

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from backend.models.agent_config import AgentConfig
from backend.models.agent_contact import AgentContact
from backend.models.task import Task


def task_agent_id():
    """Контакты без привязки обслуживает первый агент владельца, как при исполнении."""
    first_agent = aliased(AgentConfig)
    first_agent_id = (
        select(first_agent.id)
        .where(first_agent.user_id == Task.user_id)
        .order_by(first_agent.created_at, first_agent.id)
        .limit(1)
        .correlate(Task)
        .scalar_subquery()
    )
    return func.coalesce(AgentContact.agent_config_id, first_agent_id)


def requires_review(task, agent) -> bool:
    cutoff = agent.tasks_activated_at
    if cutoff is None:
        return False
    scheduled = task.scheduled_time
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=timezone.utc)
    return scheduled < cutoff
