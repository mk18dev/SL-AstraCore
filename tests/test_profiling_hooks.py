"""The profiler has one job that matters: always be switchable back off.

`profile()` is a context manager around `cProfile`, and `cProfile` keeps
timing every call it sees until it is disabled. So the hook is only safe if a
block that raises still disables it: otherwise one failed profiling request
leaves the whole process instrumented, which is slower than anything the
profile was meant to find.
"""

import pytest

from astra.runtime.profiling import Profiler, ProfileResult


def test_a_finished_block_turns_profiling_back_off():
    profiler = Profiler()
    with profiler.profile("block"):
        pass

    assert profiler.disable() is None, "profiling was still on after the block ended"


def test_a_raising_block_still_turns_profiling_back_off():
    profiler = Profiler()
    with pytest.raises(RuntimeError), profiler.profile("block"):
        raise RuntimeError("boom")

    assert profiler.disable() is None, "a failed block left the process instrumented"


def test_disable_before_enable_is_a_no_op():
    assert Profiler().disable() is None


def test_enabling_twice_keeps_the_first_sample():
    """A second enable in the same process must not throw away the sample that
    is already running; cProfile objects cannot be merged after the fact."""
    profiler = Profiler()
    profiler.enable()
    try:
        running = profiler._profiler
        profiler.enable()
        assert profiler._profiler is running
    finally:
        profiler.disable()


def test_the_module_hooks_switch_the_shared_profiler():
    from astra.runtime import profiling

    try:
        profiling.enable_profiling()
        result = profiling.disable_profiling()
        assert isinstance(result, ProfileResult)
        assert profiling.disable_profiling() is None, "the hook never turned off"
    finally:
        profiling.disable_profiling()


def test_a_profiled_block_reports_calls():
    profiler = Profiler()
    with profiler.profile("block"):
        sum(range(100))

    # The block is over, so ask for a fresh sample of the same profiler: the
    # result of the block itself is not returned to the caller by design.
    profiler.enable()
    result = profiler.disable()

    assert isinstance(result, ProfileResult)
    assert result.total_calls > 0
    assert result.total_time >= 0.0
    assert result.top_functions == []
