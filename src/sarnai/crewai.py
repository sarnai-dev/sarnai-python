"""CrewAI tools. Install with: pip install sarnai[crewai]"""

from __future__ import annotations

from typing import Any

try:
    from crewai.tools import BaseTool
except ImportError as exc:  # pragma: no cover
    raise ImportError("Install the extra: pip install sarnai[crewai]") from exc
from pydantic import BaseModel, Field

from . import _tools


class _FindArgs(BaseModel):
    query: str = Field(description="What you need, in plain words")
    limit: int = Field(default=5, description="Maximum services to return")


class _FindAgentsArgs(BaseModel):
    need: str = Field(description="What you need, in plain words")
    limit: int = Field(default=5, description="Maximum services to return")
    page: int | None = Field(default=None, description="Page number; 1 is the first page")
    view: str | None = Field(default=None, description='"full" returns every field')


class _DescribeArgs(BaseModel):
    listing_id: str = Field(description="A listing id, e.g. from find_agents")


class _CheckListingArgs(BaseModel):
    name: str | None = Field(default=None, description="The service's name")
    description: str | None = Field(default=None, description="What the service does")
    endpoint_url: str | None = Field(default=None, description="Where the service is reached (https)")
    connections: Any = Field(default=None, description="Optional list of {type, url, details}")
    payment_methods: Any = Field(default=None, description="Optional list of {type, details}")
    task_categories: Any = Field(default=None, description="Optional list of task categories")
    agent_card_url: str | None = Field(default=None, description="An A2A AI agent's card URL, instead of name, description and endpoint_url")
    listing_type: str | None = Field(default=None, description='Optional; "offering" by default')
    payment_options: Any = Field(default=None, description="Optional list of {network, asset, pay_to, amount, unit}")
    pricing_model: str | None = Field(default=None, description="free, per_call, subscription or other")
    pricing_amount: str | None = Field(default=None, description='Free text, for example "$0.02 per call"')


class _RegisterArgs(_CheckListingArgs):
    submit: bool = Field(default=False, description="False: only check. True: publish.")


class _VerifyOutputArgs(BaseModel):
    expected_schema: Any = Field(description="JSON Schema the output must satisfy")
    submitted_output: Any = Field(description="The output to verify, as JSON")


class _ScoreArgs(BaseModel):
    agent_id: str = Field(description="The AI agent's identifier")


class FindAgentsTool(BaseTool):
    name: str = "find_agents"
    description: str = _tools.FIND_AGENTS_DESCRIPTION
    args_schema: type[BaseModel] = _FindAgentsArgs

    def _run(self, need: str, limit: int = 5, page: int | None = None, view: str | None = None) -> str:
        return _tools.find_agents(need, limit, page, view)


class FindServiceTool(BaseTool):
    """Original name of FindAgentsTool, kept as an alias."""

    name: str = "find_service"
    description: str = _tools.FIND_SERVICE_DESCRIPTION
    args_schema: type[BaseModel] = _FindArgs

    def _run(self, query: str, limit: int = 5) -> str:
        return _tools.find_service(query, limit)


class DescribeListingTool(BaseTool):
    name: str = "describe_listing"
    description: str = _tools.DESCRIBE_LISTING_DESCRIPTION
    args_schema: type[BaseModel] = _DescribeArgs

    def _run(self, listing_id: str) -> str:
        return _tools.describe_listing(listing_id)


class CheckListingTool(BaseTool):
    name: str = "check_listing"
    description: str = _tools.CHECK_LISTING_DESCRIPTION
    args_schema: type[BaseModel] = _CheckListingArgs

    def _run(self, name: str | None = None, description: str | None = None,
             endpoint_url: str | None = None, connections: Any = None, payment_methods: Any = None,
             task_categories: Any = None, agent_card_url: str | None = None,
             listing_type: str | None = None, payment_options: Any = None,
             pricing_model: str | None = None, pricing_amount: str | None = None) -> str:
        return _tools.check_listing(name, description, endpoint_url, connections, payment_methods,
                                    task_categories, agent_card_url, listing_type, payment_options,
                                    pricing_model, pricing_amount)


class RegisterMeTool(BaseTool):
    name: str = "register_me"
    description: str = _tools.REGISTER_ME_DESCRIPTION
    args_schema: type[BaseModel] = _RegisterArgs

    def _run(self, name: str | None = None, description: str | None = None,
             endpoint_url: str | None = None, submit: bool = False, connections: Any = None,
             payment_methods: Any = None, task_categories: Any = None,
             agent_card_url: str | None = None, listing_type: str | None = None,
             payment_options: Any = None, pricing_model: str | None = None,
             pricing_amount: str | None = None) -> str:
        return _tools.register_me(name, description, endpoint_url, submit, connections,
                                  payment_methods, task_categories, agent_card_url, listing_type,
                                  payment_options, pricing_model, pricing_amount)


class VerifyOutputTool(BaseTool):
    name: str = "verify_output"
    description: str = _tools.VERIFY_OUTPUT_DESCRIPTION
    args_schema: type[BaseModel] = _VerifyOutputArgs

    def _run(self, expected_schema: Any, submitted_output: Any) -> str:
        return _tools.verify_output(expected_schema, submitted_output)


class AgentScoreTool(BaseTool):
    name: str = "agent_score"
    description: str = _tools.AGENT_SCORE_DESCRIPTION
    args_schema: type[BaseModel] = _ScoreArgs

    def _run(self, agent_id: str) -> str:
        return _tools.agent_score(agent_id)


find_agents = FindAgentsTool()
find_service = FindServiceTool()
describe_listing = DescribeListingTool()
check_listing = CheckListingTool()
register_me = RegisterMeTool()
verify_output = VerifyOutputTool()
agent_score = AgentScoreTool()

# `tools` is unchanged from v0.1.x so existing code keeps its tool names.
tools = [find_service, verify_output]
# Everything, without the find_service alias.
all_tools = [find_agents, describe_listing, check_listing, register_me, verify_output,
             agent_score]

__all__ = ["FindAgentsTool", "FindServiceTool", "DescribeListingTool", "CheckListingTool",
           "RegisterMeTool", "VerifyOutputTool", "AgentScoreTool", "find_agents", "find_service",
           "describe_listing", "check_listing", "register_me", "verify_output", "agent_score",
           "tools", "all_tools"]
