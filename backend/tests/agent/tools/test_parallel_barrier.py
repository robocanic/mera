"""Deterministic tests for ParallelToolBatch read-write execution barriers."""

from __future__ import annotations

import asyncio

import pytest
from backend.app.agent import (
    AgentExecutionContext,
    BaseToolExecutor,
    ToolExecutionResult,
    ToolInvocation,
)
from backend.app.agent.tools import (
    ParallelToolCoordinator,
    ToolBatchAbortedError,
)


def _ctx() -> AgentExecutionContext:
    return AgentExecutionContext(
        user_id=1,
        conversation_id=2,
        request_message_id=3,
        turn_id=4,
    )


def _inv(index: int, name: str) -> ToolInvocation:
    return ToolInvocation(
        tool_call_id=f"call_{index}",
        name=name,
        arguments="{}",
        index=index,
        context=_ctx(),
    )


@pytest.mark.asyncio
async def test_read_only_calls_run_concurrently_around_side_effect_barrier() -> None:
    """[read(0), read(1), write(2), read(3), read(4)] runs (0||1) -> 2 -> (3||4)."""
    pre_entered = [asyncio.Event(), asyncio.Event()]
    post_entered = [asyncio.Event(), asyncio.Event()]
    events: list[str] = []

    class _BarrierExecutor(BaseToolExecutor):
        async def execute(self, invocation: ToolInvocation) -> ToolExecutionResult:
            idx = invocation.index
            events.append(f"start:{idx}")
            if idx in (0, 1):
                pre_entered[idx].set()
                await pre_entered[1 - idx].wait()
            elif idx in (3, 4):
                post_entered[idx - 3].set()
                await post_entered[1 - (idx - 3)].wait()
            events.append(f"end:{idx}")
            return ToolExecutionResult(success=True, content=f'{{"idx":{idx}}}')

    invocations = [
        _inv(0, "read_file"),
        _inv(1, "glob"),
        _inv(2, "write_file"),
        _inv(3, "read_file"),
        _inv(4, "grep"),
    ]
    batch = ParallelToolCoordinator().register_batch(
        invocations,
        side_effect_indexes=frozenset({2}),
    )
    executor = _BarrierExecutor()
    committed: list[int] = []

    async def commit(inv: ToolInvocation, res: ToolExecutionResult) -> None:
        del res
        committed.append(inv.index)

    await asyncio.gather(
        *(
            batch.execute(inv, executor, on_start=lambda _: None, commit_result=commit)
            for inv in invocations
        )
    )

    assert committed == [0, 1, 2, 3, 4]
    assert events.index("end:0") < events.index("start:2")
    assert events.index("end:1") < events.index("start:2")
    assert events.index("end:2") < events.index("start:3")
    assert events.index("end:2") < events.index("start:4")


@pytest.mark.asyncio
async def test_consecutive_side_effect_calls_execute_strictly_in_order() -> None:
    events: list[str] = []

    class _SequentialCheckExecutor(BaseToolExecutor):
        async def execute(self, invocation: ToolInvocation) -> ToolExecutionResult:
            events.append(f"start:{invocation.index}")
            await asyncio.sleep(0.01)
            events.append(f"end:{invocation.index}")
            return ToolExecutionResult(success=True, content="{}")

    invocations = [_inv(0, "write_file"), _inv(1, "bash"), _inv(2, "read_file")]
    batch = ParallelToolCoordinator().register_batch(
        invocations,
        side_effect_indexes=frozenset({0, 1}),
    )

    async def noop_commit(inv: ToolInvocation, res: ToolExecutionResult) -> None:
        del inv, res

    await asyncio.gather(
        *(
            batch.execute(
                inv,
                _SequentialCheckExecutor(),
                on_start=lambda _: None,
                commit_result=noop_commit,
            )
            for inv in invocations
        )
    )

    assert events == [
        "start:0",
        "end:0",
        "start:1",
        "end:1",
        "start:2",
        "end:2",
    ]


@pytest.mark.asyncio
async def test_abort_in_earlier_call_unblocks_waiting_side_effect_call() -> None:
    class _FailingExecutor(BaseToolExecutor):
        async def execute(self, invocation: ToolInvocation) -> ToolExecutionResult:
            if invocation.index == 0:
                raise RuntimeError("boom")
            return ToolExecutionResult(success=True, content="{}")

    invocations = [_inv(0, "write_file"), _inv(1, "bash")]
    batch = ParallelToolCoordinator().register_batch(
        invocations,
        side_effect_indexes=frozenset({0, 1}),
    )

    async def noop_commit(inv: ToolInvocation, res: ToolExecutionResult) -> None:
        del inv, res

    results = await asyncio.gather(
        *(
            batch.execute(
                inv,
                _FailingExecutor(),
                on_start=lambda _: None,
                commit_result=noop_commit,
            )
            for inv in invocations
        ),
        return_exceptions=True,
    )
    assert isinstance(results[0], RuntimeError)
    assert isinstance(results[1], ToolBatchAbortedError)
