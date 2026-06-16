from types import SimpleNamespace

import pytest

from openviking.session.memory.extract_loop import ExtractLoop


class FakePageIdMap:
    def __init__(self, mapping=None):
        self.mapping = mapping or {}

    def resolve(self, page_id):
        return self.mapping.get(page_id)


class FakeProvider:
    def __init__(self, schemas):
        self.schemas = schemas
        self.read_file_contents = {}

    def get_memory_schemas(self, ctx):
        return self.schemas


class FakeIsolationHandler:
    def get_read_scope(self):
        return None

    def fill_role_ids(self, item_dict, role_scope):
        return None

    def calculate_memory_uris(self, memory_type_schema, operation, extract_context):
        return ["viking://user/default/memories/preferences/John.md"]


def make_loop(page_id_map=None):
    schema = SimpleNamespace(memory_type="preferences", fields=[])
    loop = object.__new__(ExtractLoop)
    loop.ctx = None
    loop.context_provider = FakeProvider([schema])
    loop._extract_context = SimpleNamespace(page_id_map=page_id_map or FakePageIdMap())
    loop._isolation_handler = FakeIsolationHandler()
    return loop


def test_generated_memory_uris_are_lowercased():
    loop = make_loop()

    uris = loop._canonicalize_generated_memory_uris(
        [
            "viking://user/default/memories/preferences/John.md",
            "viking://user/default/memories/entities/Pets/Four_Dogs.md",
        ]
    )

    assert uris == [
        "viking://user/default/memories/preferences/john.md",
        "viking://user/default/memories/entities/pets/four_dogs.md",
    ]


@pytest.mark.asyncio
async def test_resolve_operations_lowercases_only_new_generated_uris():
    loop = make_loop()
    operations = SimpleNamespace(
        preferences=[{"topic": "John", "content": "likes tea", "page_id": 100}],
        delete_uris=[],
        links=[],
    )

    resolved, _ = await loop.resolve_operations(operations)

    assert resolved.upsert_operations[0].uris == [
        "viking://user/default/memories/preferences/john.md"
    ]


@pytest.mark.asyncio
async def test_resolve_operations_preserves_existing_page_id_uri():
    existing_uri = "viking://user/default/memories/preferences/John.md"
    loop = make_loop(FakePageIdMap({7: existing_uri}))
    operations = SimpleNamespace(
        preferences=[{"topic": "John", "content": "likes tea", "page_id": 7}],
        delete_uris=[],
        links=[],
    )

    resolved, _ = await loop.resolve_operations(operations)

    assert resolved.upsert_operations[0].uris == [existing_uri]
