"""The chat graph. Each node does one job; the edges decide which node runs next.

check_emergency -> detect_language -> load_chat -> code_rules -> search_faq -> ask_llm -> respond
Any emergency goes straight to alert_staff. A handoff goes to hand_off. The LLM node is the only
one that calls the LLM, and no path visits it twice, so a message uses one LLM call at most.
"""

import os
from functools import lru_cache

from langgraph.graph import END, START, StateGraph

from app.agents import nodes
from app.agents.state import GraphState

# LangSmith can upload every chat to its cloud. Keep it off, whatever this computer is set to.
os.environ["LANGSMITH_TRACING"] = os.environ["LANGCHAIN_TRACING_V2"] = "false"


def after_language(state: GraphState) -> str:
    return "alert_staff" if state["emergency"] else "load_chat"


def after_load(state: GraphState) -> str:
    waiting = state["session_state"] == nodes.SessionState.HUMAN_HANDOFF
    return END if waiting else "code_rules"


def _finished(state: GraphState) -> str | None:
    if state.get("handoff"):
        return "hand_off"
    return "save_reply" if state.get("reply") else None


def after_rules(state: GraphState) -> str:
    return _finished(state) or "search_faq"


def after_faq(state: GraphState) -> str:
    return _finished(state) or "ask_llm"


def after_llm(state: GraphState) -> str:
    # The emergency comes first, whatever the confidence is.
    if state.get("emergency"):
        return "alert_staff"
    return _finished(state) or "respond"


def after_respond(state: GraphState) -> str:
    return _finished(state) or "save_reply"


@lru_cache
def chat_graph():
    graph = StateGraph(GraphState, context_schema=nodes.Tools)
    for node in (
        nodes.check_emergency,
        nodes.detect_language,
        nodes.alert_staff,
        nodes.load_chat,
        nodes.code_rules,
        nodes.search_faq,
        nodes.ask_llm,
        nodes.respond,
        nodes.hand_off,
        nodes.save_reply,
    ):
        graph.add_node(node.__name__, node)

    graph.add_edge(START, "check_emergency")
    graph.add_edge("check_emergency", "detect_language")
    graph.add_conditional_edges("detect_language", after_language, ["alert_staff", "load_chat"])
    graph.add_conditional_edges("load_chat", after_load, ["code_rules", END])
    graph.add_conditional_edges("code_rules", after_rules, ["hand_off", "save_reply", "search_faq"])
    graph.add_conditional_edges("search_faq", after_faq, ["hand_off", "save_reply", "ask_llm"])
    graph.add_conditional_edges(
        "ask_llm", after_llm, ["alert_staff", "hand_off", "save_reply", "respond"]
    )
    graph.add_conditional_edges("respond", after_respond, ["hand_off", "save_reply"])
    for last in ("alert_staff", "hand_off", "save_reply"):
        graph.add_edge(last, END)
    return graph.compile()
