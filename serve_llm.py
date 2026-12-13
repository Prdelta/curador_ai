#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Servidor LLM OpenAI-compatible usando transformers (Python puro, sin binarios nativos).
Compatible con CuradorAI: expone /v1/chat/completions y /v1/models.

Uso:
    python serve_llm.py

Requiere:
    - models_hf/Qwen2.5-Coder-7B/ (descargado con snapshot_download)
    - accelerate, torch, transformers, fastapi, uvicorn
"""

from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Literal

import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer
from threading import Thread

# ──────────────────────────────────────────────
# CONFIG
# ──────────────────────────────────────────────
MODEL_DIR = "models_hf/Qwen2.5-Coder-7B"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
MAX_CTX = 8192  # Contexto generoso para RAG + historial

print(f"[CONFIG] Dispositivo: {DEVICE}")
print(f"[CONFIG] Modelo: {MODEL_DIR}")
print(f"[CONFIG] Contexto máx: {MAX_CTX}")

# ──────────────────────────────────────────────
# CARGA DIFERIDA (lifespan)
# ──────────────────────────────────────────────
model = None
tokenizer = None


def load_model():
    global model, tokenizer
    print("[LOAD] Cargando tokenizer...")
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_DIR,
        trust_remote_code=True,
        use_fast=True,
    )
    print("[LOAD] Cargando modelo (30-60s primera vez)...")
    model = AutoModelForCausalLM.from_pretrained(
        MODEL_DIR,
        torch_dtype=torch.float16 if DEVICE == "cuda" else torch.float32,
        device_map="auto" if DEVICE == "cuda" else None,
        trust_remote_code=True,
        low_cpu_mem_usage=True,
        max_memory={0: "14GiB", "cpu": "20GiB"} if DEVICE == "cuda" else None,
    )
    if DEVICE == "cpu":
        model = model.to(DEVICE)
    model.eval()
    print("[OK] Modelo listo")


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_model()
    yield
    # cleanup si hace falta


# ──────────────────────────────────────────────
# ESQUEMAS OpenAI-compatible
# ──────────────────────────────────────────────
class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatCompletionRequest(BaseModel):
    model: str = "qwen"
    messages: list[ChatMessage]
    temperature: float = 0.0
    max_tokens: int = 2048
    stream: bool = False
    top_p: float = 0.95


class ChatCompletionChoice(BaseModel):
    index: int
    message: ChatMessage
    finish_reason: str = "stop"


class ChatCompletionResponse(BaseModel):
    id: str = Field(default_factory=lambda: f"chatcmpl-{int(time.time() * 1000)}")
    object: str = "chat.completion"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str = "qwen"
    choices: list[ChatCompletionChoice]
    usage: dict = Field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})


# ──────────────────────────────────────────────
# FORMATO CHAT QWEN
# ──────────────────────────────────────────────
def format_messages(messages: list[ChatMessage]) -> str:
    """Plantilla de chat Qwen2.5 (ChatML)."""
    prompt = ""
    for msg in messages:
        if msg.role == "system":
            prompt += f"<|im_start|>system\n{msg.content}<|im_end|>\n"
        elif msg.role == "user":
            prompt += f"<|im_start|>user\n{msg.content}<|im_end|>\n"
        elif msg.role == "assistant":
            prompt += f"<|im_start|>assistant\n{msg.content}<|im_end|>\n"
    prompt += "<|im_start|>assistant\n"
    return prompt


# ──────────────────────────────────────────────
# APP FASTAPI
# ──────────────────────────────────────────────
app = FastAPI(title="CuradorAI LLM Server (transformers)", lifespan=lifespan)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "device": DEVICE,
        "model": "Qwen2.5-Coder-7B",
        "max_context": MAX_CTX,
    }


@app.get("/v1/models")
async def list_models():
    return {
        "object": "list",
        "data": [
            {
                "id": "qwen",
                "object": "model",
                "created": int(time.time()),
                "owned_by": "curador-ai",
                "max_context": MAX_CTX,
            }
        ],
    }


@app.post("/v1/chat/completions")
async def chat_completions(req: ChatCompletionRequest):
    if model is None or tokenizer is None:
        raise HTTPException(503, "Modelo cargando, reintente en unos segundos")

    prompt = format_messages(req.messages)
    inputs = tokenizer(prompt, return_tensors="pt", truncation=True, max_length=MAX_CTX).to(DEVICE)

    streamer = TextIteratorStreamer(
        tokenizer, skip_prompt=True, skip_special_tokens=True
    )

    gen_kwargs = dict(
        **inputs,
        streamer=streamer,
        max_new_tokens=min(req.max_tokens, MAX_CTX - inputs.input_ids.shape[1]),
        temperature=req.temperature if req.temperature > 0 else 0.01,
        do_sample=req.temperature > 0,
        top_p=req.top_p,
        repetition_penalty=1.1,
        eos_token_id=tokenizer.eos_token_id,
        pad_token_id=tokenizer.pad_token_id,
    )

    thread = Thread(target=model.generate, kwargs=gen_kwargs)
    thread.start()

    if req.stream:
        async def token_generator() -> AsyncGenerator[str, None]:
            for token in streamer:
                chunk = {
                    "id": f"chatcmpl-{int(time.time() * 1000)}",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": "qwen",
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"content": token},
                            "finish_reason": None,
                        }
                    ],
                }
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(token_generator(), media_type="text/event-stream")

    # No streaming
    generated = ""
    for token in streamer:
        generated += token
    thread.join()

    # Tokens aprox
    prompt_tokens = inputs.input_ids.shape[1]
    completion_tokens = len(tokenizer.encode(generated, add_special_tokens=False))

    return ChatCompletionResponse(
        choices=[
            ChatCompletionChoice(
                index=0,
                message=ChatMessage(role="assistant", content=generated.strip()),
            )
        ],
        usage={
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    )


# ──────────────────────────────────────────────
# ENTRYPOINT
# ──────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8080, log_level="info")