from asyncio import to_thread
from collections.abc import Callable, Coroutine
from functools import wraps


def in_thread[**P, T](fn: Callable[P, T]) -> Callable[P, Coroutine[None, None, T]]:
    @wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        return await to_thread(fn, *args, **kwargs)

    return wrapper
