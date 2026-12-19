"""Tests for ReAct agent stream terminal-event lifecycle handling."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from dbgpt.core.interface.message import StorageConversation
from dbgpt.core.interface.prompt import PromptTemplate
from dbgpt.storage.chat_history.chat_history_db import (
    ChatHistoryEntity,
    ChatHistoryMessageEntity,
)
from dbgpt.storage.chat_history.storage_adapter import (
    DBMessageStorageItemAdapter,
    DBStorageConversationItemAdapter,
)
from dbgpt.storage.metadata.db_manager import DatabaseManager
from dbgpt.storage.metadata.db_storage import SQLAlchemyStorage
from dbgpt_app.openapi.api_v1 import agentic_data_api
from dbgpt_app.openapi.api_v1.react_final import AgentFinalAnswer


def test_analysis_prompt_preserves_conclusion_and_ignores_legacy_font():
    conclusion = "Summarize three findings. Keep {{ 2 + 2 }} as text."
    template = agentic_data_api._analysis_presentation_prompt(
        {
            "analysis_prompt": {
                "chart_title_font": "SimHei",
                "report_conclusion": conclusion,
            }
        }
    )
    prompt = PromptTemplate(
        template=template, input_variables=[], template_format="jinja2"
    ).format()

    assert "所有图表标题使用简体中文。" in prompt
    assert "Microsoft YaHei" in prompt
    assert "SimHei" not in prompt
    assert conclusion in prompt


def test_analysis_prompt_uses_default_font_when_no_preference_is_saved():
    prompt = agentic_data_api._analysis_presentation_prompt(None)

    assert "所有图表标题使用简体中文。" in prompt
    assert "Microsoft YaHei" in prompt
    assert "Report conclusion preference" not in prompt


def _decode_sse_event(event: str):
    assert event.startswith("data: ")
    return json.loads(event.removeprefix("data: ").strip())


def test_history_failure_does_not_drop_final_or_done(caplog) -> None:
    class _FailingStorageConversation:
        def add_view_message(self, payload: str) -> None:
            raise RuntimeError("history storage unavailable")

        def end_current_round(self) -> None:
            raise AssertionError("must stop after the first persistence failure")

        def save_to_storage(self) -> None:
            raise AssertionError("must stop after the first persistence failure")

    events = agentic_data_api._react_terminal_events(
        _FailingStorageConversation(),
        '{"type":"react-agent"}',
        AgentFinalAnswer(content="answer"),
    )

    assert [_decode_sse_event(event) for event in events] == [
        {
            "type": "final",
            "protocol_version": 2,
            "content": "answer",
            "citations": [],
        },
        {"type": "done"},
    ]
    assert "Failed to persist ReAct agent history" in caplog.text


@pytest.mark.asyncio
async def test_closing_stream_cancels_and_awaits_agent_task(monkeypatch) -> None:
    task_started = asyncio.Event()
    task_finished = asyncio.Event()
    created_tasks = []

    async def _agent_work() -> None:
        task_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            task_finished.set()

    async def _fake_stream_impl(
        dialogue, tool_mode="full", agent_task_holder=None, **kwargs
    ):
        del dialogue, tool_mode
        task = asyncio.create_task(_agent_work())
        created_tasks.append(task)
        agent_task_holder.append(task)
        await task_started.wait()
        yield "data: first\n\n"
        await asyncio.Event().wait()

    monkeypatch.setattr(
        agentic_data_api,
        "_react_agent_stream_impl",
        _fake_stream_impl,
    )

    stream = agentic_data_api._react_agent_stream(SimpleNamespace())
    assert await anext(stream) == "data: first\n\n"

    await stream.aclose()

    assert len(created_tasks) == 1
    assert created_tasks[0].cancelled()
    assert created_tasks[0].done()
    assert task_finished.is_set()


@pytest.mark.asyncio
async def test_runtime_failure_emits_structured_final_and_done(
    monkeypatch, caplog
) -> None:
    async def _failing_stream_impl(
        dialogue, tool_mode="full", agent_task_holder=None, **kwargs
    ):
        del dialogue, tool_mode, agent_task_holder
        if False:
            yield ""
        raise RuntimeError("model stream failed")

    monkeypatch.setattr(
        agentic_data_api,
        "_react_agent_stream_impl",
        _failing_stream_impl,
    )

    events = [
        _decode_sse_event(event)
        async for event in agentic_data_api._react_agent_stream(SimpleNamespace())
    ]

    assert events == [
        {
            "type": "final",
            "protocol_version": 2,
            "content": "抱歉，回答生成过程中发生错误，请重试。",
            "citations": [],
        },
        {"type": "done"},
    ]
    assert "ReAct agent stream failed before normal completion" in caplog.text


@pytest.mark.asyncio
async def test_runtime_failure_does_not_duplicate_a_final_event(monkeypatch) -> None:
    async def _partially_failing_stream_impl(
        dialogue, tool_mode="full", agent_task_holder=None, **kwargs
    ):
        del dialogue, tool_mode, agent_task_holder
        yield agentic_data_api._sse_event(
            AgentFinalAnswer(content="answer").to_sse_payload()
        )
        raise RuntimeError("failed after final")

    monkeypatch.setattr(
        agentic_data_api,
        "_react_agent_stream_impl",
        _partially_failing_stream_impl,
    )

    events = [
        _decode_sse_event(event)
        async for event in agentic_data_api._react_agent_stream(SimpleNamespace())
    ]

    assert [event["type"] for event in events] == ["final", "done"]
    assert events[0]["content"] == "answer"


@pytest.mark.asyncio
async def test_response_disconnect_closes_stream_and_agent_task(monkeypatch) -> None:
    task_started = asyncio.Event()
    task_finished = asyncio.Event()
    body_send_started = asyncio.Event()
    never = asyncio.Event()
    created_tasks = []

    async def _agent_work() -> None:
        task_started.set()
        try:
            await never.wait()
        finally:
            task_finished.set()

    async def _fake_stream_impl(
        dialogue, tool_mode="full", agent_task_holder=None, **kwargs
    ):
        del dialogue, tool_mode
        task = asyncio.create_task(_agent_work())
        created_tasks.append(task)
        agent_task_holder.append(task)
        await task_started.wait()
        yield agentic_data_api._sse_event({"type": "step", "content": "first"})
        await never.wait()

    async def _send(message) -> None:
        if message["type"] == "http.response.body" and message.get("more_body"):
            body_send_started.set()
            await never.wait()

    async def _receive():
        await body_send_started.wait()
        return {"type": "http.disconnect"}

    monkeypatch.setattr(
        agentic_data_api,
        "_react_agent_stream_impl",
        _fake_stream_impl,
    )
    response = agentic_data_api._AgentStreamingResponse(
        agentic_data_api._react_agent_stream(SimpleNamespace()),
        media_type="text/event-stream",
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/chat/react-agent",
        "headers": [],
        "asgi": {"version": "3.0", "spec_version": "2.0"},
    }

    await asyncio.wait_for(response(scope, _receive, _send), timeout=1)

    assert len(created_tasks) == 1
    assert created_tasks[0].cancelled()
    assert created_tasks[0].done()
    assert task_finished.is_set()


@pytest.fixture
def conversation_storages():
    # Use the same SQLAlchemy storage and models as the history API.
    manager = DatabaseManager.build_from("sqlite:///:memory:")
    ChatHistoryEntity.__table__.create(manager.engine)
    ChatHistoryMessageEntity.__table__.create(manager.engine)
    try:
        yield (
            SQLAlchemyStorage(
                manager, ChatHistoryEntity, DBStorageConversationItemAdapter()
            ),
            SQLAlchemyStorage(
                manager, ChatHistoryMessageEntity, DBMessageStorageItemAdapter()
            ),
        )
    finally:
        manager.engine.dispose()


@pytest.mark.asyncio
async def test_disconnected_turn_keeps_question_and_streamed_progress(
    monkeypatch, conversation_storages
):
    conv_storage, message_storage = conversation_storages

    def load_conversation():
        return StorageConversation(
            "refresh-test", conv_storage=conv_storage, message_storage=message_storage
        )

    async def fake_stream(dialogue, checkpoint_holder, **kwargs):
        conv = load_conversation()
        conv.start_new_round()
        conv.add_user_message("统计每年销售额")
        checkpoint = agentic_data_api._ReactHistoryCheckpoint(conv, [])
        checkpoint_holder.append(checkpoint)
        yield agentic_data_api._sse_event(
            {"type": "step.start", "id": "sql", "title": "SQL 查询"}
        )
        yield agentic_data_api._sse_event(
            {
                "type": "step.meta",
                "id": "sql",
                "action": "sql_query",
                "action_input": {"sql": "SELECT 100"},
            }
        )
        yield agentic_data_api._sse_event(
            {
                "type": "step.chunk",
                "id": "sql",
                "output_type": "text",
                "content": "2023: 100",
            }
        )
        await asyncio.Event().wait()

    monkeypatch.setattr(agentic_data_api, "_react_agent_stream_impl", fake_stream)
    chunk_sent = asyncio.Event()

    async def send(message):
        if message["type"] != "http.response.body" or not message.get("body"):
            return
        event = _decode_sse_event(message["body"].decode("utf-8"))
        if event["type"] == "step.chunk":
            current = load_conversation()
            assert [msg.type for msg in current.messages] == ["human", "view"]
            assert current.messages[0].content == "统计每年销售额"
            partial = json.loads(current.messages[1].content)
            assert partial["steps"][0]["outputs"][0]["content"] == "2023: 100"
            chunk_sent.set()
            await asyncio.Event().wait()

    async def receive():
        await chunk_sent.wait()
        return {"type": "http.disconnect"}

    response = agentic_data_api._AgentStreamingResponse(
        agentic_data_api._react_agent_stream(SimpleNamespace()),
        media_type="text/event-stream",
    )
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/chat/react-agent",
        "headers": [],
        "asgi": {"version": "3.0", "spec_version": "2.0"},
    }
    await asyncio.wait_for(response(scope, receive, send), timeout=2)
    restored = load_conversation()
    assert len(restored.messages) == 2
    payload = json.loads(restored.messages[1].content)
    assert "中断" in payload["final_content"]
    assert payload["steps"][0]["status"] == "failed"
    assert payload["steps"][0]["outputs"][0]["content"] == "2023: 100"
    assert json.loads(payload["steps"][0]["action_input"]) == {"sql": "SELECT 100"}


def test_completed_checkpoint_replaces_view_without_duplicating_round(
    conversation_storages,
):
    conv_storage, message_storage = conversation_storages
    conv = StorageConversation(
        "complete-test", conv_storage=conv_storage, message_storage=message_storage
    )
    conv.start_new_round()
    conv.add_user_message("第一个问题")
    checkpoint = agentic_data_api._ReactHistoryCheckpoint(conv, [])
    final = AgentFinalAnswer(content="成功生成答案")
    payload = checkpoint._payload(final.content)
    agentic_data_api._react_terminal_events(conv, payload, final, checkpoint)
    checkpoint.interrupt()

    restored = StorageConversation(
        "complete-test", conv_storage=conv_storage, message_storage=message_storage
    )
    assert len(restored.messages) == 2
    assert json.loads(restored.messages[1].content)["final_content"] == final.content
    restored.start_new_round()
    restored.add_user_message("第二个问题")
    agentic_data_api._ReactHistoryCheckpoint(restored, [])
    again = StorageConversation(
        "complete-test", conv_storage=conv_storage, message_storage=message_storage
    )
    assert len(again.messages) == 4
    assert json.loads(again.messages[1].content)["final_content"] == final.content
