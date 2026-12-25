from __future__ import annotations

import asyncio
import types
import unittest
from unittest.mock import AsyncMock, patch

from llm_council.llm_client import LLMClient, StreamUpdate
from llm_council.schemas import ArchitectBlueprint
from llm_council.settings import DEFAULT_MODEL_MAP, RACE_MODELS, get_settings


class NvidiaNimTests(unittest.IsolatedAsyncioTestCase):
    def test_default_model_map_routes_generators_and_council_roles(self):
        self.assertEqual(
            {DEFAULT_MODEL_MAP[f"generator_{index}"] for index in range(1, 6)},
            {"auto"},
        )
        self.assertEqual(
            {DEFAULT_MODEL_MAP[role] for role in ("critic", "architect", "finalizer")},
            {"auto"},
        )

    def test_client_uses_nvidia_api_settings(self):
        with patch.dict(
            "os.environ",
            {
                "NVIDIA_API_KEY": "nvapi-server-key",
                "NVIDIA_API_BASE_URL": "https://example.nvidia.test/v1",
            },
            clear=False,
        ):
            settings = get_settings()

        with patch("llm_council.llm_client.AsyncOpenAI") as async_openai:
            LLMClient(settings=settings)

        async_openai.assert_called_once_with(
            api_key="nvapi-server-key",
            base_url="https://example.nvidia.test/v1",
        )

    async def test_connection_request_has_no_provider_specific_headers(self):
        client = LLMClient(api_key="nvapi-test-key", settings=get_settings())
        request = AsyncMock()
        request.return_value = types.SimpleNamespace()
        client.openai_client = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=request)),
        )

        await client.check_connection("vendor/single")

        self.assertEqual(request.await_args.kwargs["model"], "vendor/single")
        self.assertNotIn("extra_headers", request.await_args.kwargs)
        self.assertEqual(request.await_args.kwargs["max_tokens"], 1)

    async def test_stream_generate_preserves_deltas_and_terminal_usage(self):
        client = LLMClient(api_key="nvapi-test-key", settings=get_settings())

        async def chunks():
            yield types.SimpleNamespace(
                choices=[types.SimpleNamespace(delta=types.SimpleNamespace(content="Hello "))],
                usage=None,
            )
            yield types.SimpleNamespace(
                choices=[types.SimpleNamespace(delta=types.SimpleNamespace(content="world"))],
                usage=None,
            )
            yield types.SimpleNamespace(
                choices=[],
                usage=types.SimpleNamespace(prompt_tokens=12, completion_tokens=4, total_tokens=16),
            )

        request = AsyncMock(return_value=chunks())
        client.openai_client = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=request)),
        )

        updates = [update async for update in client.stream_generate("Hello", model="vendor/single")]

        self.assertEqual("".join(update.delta for update in updates), "Hello world")
        self.assertEqual(updates[-1].usage, {"prompt": 12, "completion": 4, "total": 16})
        self.assertTrue(request.await_args.kwargs["stream"])
        self.assertNotIn("extra_headers", request.await_args.kwargs)

    async def test_stream_chat_preserves_reasoning_and_does_not_set_a_token_cap(self):
        client = LLMClient(api_key="nvapi-test-key", settings=get_settings())

        async def chunks():
            yield types.SimpleNamespace(
                choices=[types.SimpleNamespace(delta=types.SimpleNamespace(content=None, reasoning_content="Checking the report."))],
                usage=None,
            )
            yield types.SimpleNamespace(
                choices=[types.SimpleNamespace(delta=types.SimpleNamespace(content="Grounded answer.", reasoning_content=None))],
                usage=None,
            )
            yield types.SimpleNamespace(choices=[], usage=types.SimpleNamespace(prompt_tokens=8, completion_tokens=5, total_tokens=13))

        request = AsyncMock(return_value=chunks())
        client.openai_client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=request)))

        updates = [update async for update in client.stream_chat(
            [{"role": "system", "content": "Final report"}, {"role": "user", "content": "Explain it"}],
            model="vendor/single",
        )]

        self.assertEqual("".join(update.reasoning for update in updates), "Checking the report.")
        self.assertEqual("".join(update.delta for update in updates), "Grounded answer.")
        self.assertEqual(request.await_args.kwargs["reasoning_effort"], "medium")
        self.assertNotIn("max_tokens", request.await_args.kwargs)



class RaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = LLMClient(api_key="nvapi-test-key", settings=get_settings())
        self.client.mock_mode = False
        self.cancelled: list[str] = []

    def script(self, plans):
        """Replace the single-model stream with (delay, text or exception) per candidate."""
        async def fake(messages, model, **kwargs):
            delay, result = plans[RACE_MODELS.index(model)]
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                self.cancelled.append(model)
                raise
            if isinstance(result, Exception):
                raise result
            yield StreamUpdate(delta=result)
            yield StreamUpdate(usage={"prompt": 1, "completion": 1, "total": 2}, model=model)

        self.client._stream_model = fake

    async def run_race(self, **kwargs):
        return [update async for update in self.client.stream_generate("Hi", model="auto", **kwargs)]

    async def test_first_answer_wins_and_the_others_are_cancelled(self):
        self.script([(5, "slow"), (0.01, "fast"), (5, "slower")])
        updates = await self.run_race()

        self.assertEqual("".join(update.delta for update in updates), "fast")
        self.assertEqual(updates[-1].model, RACE_MODELS[1])
        self.assertEqual(sorted(self.cancelled), sorted([RACE_MODELS[0], RACE_MODELS[2]]))

    async def test_a_failing_model_does_not_end_the_race(self):
        self.script([(0, RuntimeError("410 Gone")), (0.01, "answer"), (5, "slow")])
        updates = await self.run_race()

        self.assertEqual("".join(update.delta for update in updates), "answer")

    async def test_race_fails_only_when_every_model_fails(self):
        self.script([(0, RuntimeError("one")), (0, RuntimeError("two")), (0, RuntimeError("three"))])

        with self.assertRaisesRegex(RuntimeError, "All race models failed"):
            await self.run_race()

    async def test_structured_race_skips_an_invalid_answer(self):
        blueprint = '{"structure": ["a"], "tone_guidelines": "b", "missing_facts_to_add": [], "critique_integration": "c"}'
        self.script([(0, "not json"), (0.02, blueprint), (5, "slow")])
        updates = await self.run_race(schema=ArchitectBlueprint)

        self.assertEqual("".join(update.delta for update in updates), blueprint)

    async def test_retired_model_ids_race_the_pool(self):
        self.script([(0, "pool answer"), (5, "x"), (5, "y")])
        updates = [u async for u in self.client.stream_generate("Hi", model="openai/gpt-oss-20b")]

        self.assertEqual(updates[-1].model, RACE_MODELS[0])


if __name__ == "__main__":
    unittest.main()
