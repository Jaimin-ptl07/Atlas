"""In-memory doubles for storage/queue — keep service tests hermetic."""


class InMemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def ensure_bucket(self) -> None: ...

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    async def get(self, key: str) -> bytes:
        return self.objects[key][0]


class FakeQueue:
    def __init__(self) -> None:
        self.items: list[str] = []
        self.fail_on_push = False

    async def push(self, job_id: str) -> None:
        if self.fail_on_push:
            raise ConnectionError("redis down")
        self.items.append(job_id)

    async def clear(self) -> None: ...

    async def close(self) -> None: ...
