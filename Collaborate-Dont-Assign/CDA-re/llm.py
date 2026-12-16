"""LLM wrappers. Every call returns one parsed JSON dict.

`key` names the call ("offer:R1", "plan:R2", "plan:R2:fix", "propose:R3", "graph") so the log shows
who said what and the mock can answer by key.
"""
from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Callable

from core import SETTINGS


def parse_json(text: str) -> dict:
    text = re.sub(r"```(?:json)?", "", text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def image_part(path: str, detail: str = "low") -> dict | None:
    """Same encoding as experiment/joint_plan_format.image_part (original file, base64, detail)."""
    p = Path(path)
    if not p.exists():
        print(f"  [warn] image not found, skipped: {path}")
        return None
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    b64 = base64.b64encode(p.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}", "detail": detail}}


PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


def prompt(name: str, **values) -> str:
    """Fill prompts/<name>.txt with str.format (the files are used word for word)."""
    return (PROMPT_DIR / f"{name}.txt").read_text(encoding="utf-8").format(**values).rstrip("\n")


class BaseLLM:
    def __init__(self):
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.by_stage: dict[str, dict] = {}         # stage -> calls / tokens / seconds
        self.io_log: list[dict] = []

    STAGE_OF = {"offer": "stage1", "plan": "stage2", "propose": "stage3", "graph": "stage4"}

    def _stage(self, key: str) -> dict:
        name = self.STAGE_OF.get(key.split(":")[0], key.split(":")[0])
        return self.by_stage.setdefault(name, {"llm_calls": 0, "prompt_tokens": 0,
                                               "completion_tokens": 0, "api_sec": 0.0})

    def _count_tokens(self, key: str, prompt_tokens: int, completion_tokens: int) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        st = self._stage(key)
        st["prompt_tokens"] += prompt_tokens
        st["completion_tokens"] += completion_tokens

    async def complete(self, system: str, user: str, *, key: str, images: list[str] | None = None,
                       api_retries: int = 3) -> dict | None:
        """One call -> parsed JSON. Network errors are retried with backoff. Invalid JSON is asked
        again ONCE with a reminder; if it is still invalid, None is returned (caller records it)."""
        last_err = None
        for attempt in range(2):
            prompt = user if attempt == 0 else (
                user + f"\n\nYour previous output was not valid JSON ({last_err}). "
                       f"Return ONLY one JSON object.")
            raw = None
            t0 = time.time()
            for k in range(api_retries + 1):
                try:
                    raw = await self._raw(system, prompt, key=key, images=images or [])
                    break
                except Exception:  # noqa: BLE001  network / rate limit / server error
                    if k == api_retries:
                        raise
                    await asyncio.sleep(2 ** k * 2)
            self.calls += 1
            sec = round(time.time() - t0, 2)
            st = self._stage(key)
            st["llm_calls"] += 1
            st["api_sec"] = round(st["api_sec"] + sec, 2)
            entry = {"key": key, "attempt": attempt, "system": system, "user": prompt,
                     "n_images": len(images or []), "raw": raw, "sec": sec}
            try:
                out = parse_json(raw)
                if not isinstance(out, dict):
                    raise ValueError("top level is not a JSON object")
                entry["output"] = out
                self.io_log.append(entry)
                return out
            except Exception as e:  # noqa: BLE001
                last_err = str(e)[:120]
                entry["error"] = last_err
                self.io_log.append(entry)
        return None

    async def _raw(self, system: str, user: str, *, key: str, images: list[str]) -> str:
        raise NotImplementedError

    def usage(self) -> dict:
        return {"llm_calls": self.calls, "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.prompt_tokens + self.completion_tokens,
                "by_stage": self.by_stage}


class OpenAILLM(BaseLLM):
    """gpt-4o style models get `temperature`; reasoning models get `reasoning_effort` instead."""

    def __init__(self, model: str = SETTINGS["model"], temperature: float = SETTINGS["temperature"],
                 image_detail: str = SETTINGS["image_detail"], reasoning_effort: str = "medium",
                 max_concurrency: int = 4):
        super().__init__()
        self.model = model
        self.temperature = temperature
        self.image_detail = image_detail
        self.reasoning_effort = reasoning_effort
        self.is_reasoning = not model.startswith(("gpt-4", "gpt-3"))
        self.max_concurrency = max_concurrency
        self._loop = None
        self.client = None
        self.sem = None

    def _ensure_loop(self) -> None:
        from openai import AsyncOpenAI
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._loop = loop
            self.client = AsyncOpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
            self.sem = asyncio.Semaphore(self.max_concurrency)

    async def _raw(self, system, user, *, key, images) -> str:
        self._ensure_loop()
        content: list[dict] = [{"type": "text", "text": user}]
        content += [p for p in (image_part(path, self.image_detail) for path in images) if p]
        kw = {"reasoning_effort": self.reasoning_effort} if self.is_reasoning else {"temperature": self.temperature}
        async with self.sem:
            r = await self.client.chat.completions.create(
                model=self.model, response_format={"type": "json_object"},
                messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                **kw)
        if r.usage:
            self._count_tokens(key, r.usage.prompt_tokens, r.usage.completion_tokens)
        return r.choices[0].message.content or ""


class MockLLM(BaseLLM):
    """No API. Answers from `script` (key -> JSON dict) first, otherwise from `responder`
    (a function (key, system, user) -> dict). Default responder: mock_responses.default_responder."""

    def __init__(self, script: dict | None = None,
                 responder: Callable[[str, str, str], dict] | None = None):
        super().__init__()
        self.script = script or {}
        if responder is None:
            from mock_responses import default_responder
            responder = default_responder
        self.responder = responder

    async def _raw(self, system, user, *, key, images) -> str:
        if key in self.script:
            return json.dumps(self.script[key])
        return json.dumps(self.responder(key, system, user))
