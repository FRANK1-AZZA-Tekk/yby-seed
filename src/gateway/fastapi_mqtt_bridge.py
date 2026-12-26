"""
Gateway YBY SEED — FastAPI + MQTT Bridge com Backpressure

Responsabilidade:
- Receber telemetria MQTT de wearables (ESP32-S3)
- Enfileirar mensagens com backpressure (asyncio.Queue)
- Processar em thread pool separado (evitar freeze do event loop)
- Armazenar telemetria (LanceDB legado/deprecated; MVP vetorial = pgvector)

Arquitetura:
[ESP32-S3] → [MQTT Broker] → [mqtt_listener.py] → [asyncio.Queue] → [FastAPI worker] → [LanceDB]

Backpressure:
- Queue maxsize=1000 (evita OOM)
- Worker consome 10 msgs/batch (throughput otimizado)
- LanceDB index_cache_size=128 (evita OOM em datasets grandes)

Licença: MIT
"""

import asyncio
import hashlib
import json
import logging
import math
from asyncio import Queue
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .auth import check_token
from .config import settings
from .lancedb_client import LanceDBClient
from .mqtt_listener import TelemetryPayload, mqtt_runtime, parse_telemetry_payload
from .queue_batch import collect_queue_batch

logger = logging.getLogger(__name__)

# Backpressure queue (max 1000 mensagens)
mqtt_queue: Queue = Queue(maxsize=1000)

# LanceDB client (memory-mapped, cache limitado)
db_client = LanceDBClient(
    db_path=settings.LANCEDB_PATH,
    index_cache_size=128
)

# WebSocket clients (para dashboard em tempo real)
websocket_clients: List[WebSocket] = []
_ws_queues: Dict[WebSocket, Queue] = {}


async def _telemetry_worker() -> None:
    """Worker que consome mensagens da queue em batch."""
    logger.info("👷 Worker iniciado")
    while True:
        batch = await collect_queue_batch(mqtt_queue, max_items=10, first_timeout=1.0)

        if batch:
            try:
                await process_batch(batch)
                logger.info("✅ Batch processado: %d mensagens", len(batch))
            except Exception as e:
                logger.error("❌ Erro ao processar batch: %s", e)
            finally:
                for _ in batch:
                    mqtt_queue.task_done()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Inicializa DB/listeners no startup e encerra tarefas/conexões no shutdown."""
    logger.info("🚀 Inicializando YBY SEED Gateway...")
    await db_client.init_tables()

    from .mqtt_listener import mqtt_listener_supervised

    tasks = [
        asyncio.create_task(mqtt_listener_supervised(mqtt_queue)),
        asyncio.create_task(_telemetry_worker()),
    ]
    logger.info("✅ Gateway inicializado")
    try:
        yield
    finally:
        logger.info("🛑 Fechando Gateway...")
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await db_client.close()
        for ws in list(websocket_clients):
            _ws_queues.pop(ws, None)
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                logger.debug("Falha ao fechar websocket no shutdown", exc_info=True)
        websocket_clients.clear()


app = FastAPI(
    title="YBY SEED Gateway",
    description="Gateway IoT para wearables ESP32-S3 com IA local",
    version="1.1.0",
    lifespan=lifespan,
)


def _guard(headers) -> None:
    allowed, status, detail = check_token(headers, settings.GATEWAY_TOKEN)
    if not allowed:
        raise HTTPException(status_code=status, detail=detail)


@app.exception_handler(RequestValidationError)
async def _validation_as_400(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """Mantém 400 no payload inválido (contrato HTTP anterior ao modelo Pydantic)."""

    return JSONResponse(status_code=400, content={"detail": exc.errors()})


@app.post("/telemetry")
async def receive_telemetry(data: TelemetryPayload, request: Request):
    """
    Endpoint HTTP para telemetria (fallback se MQTT falhar).
    """
    _guard(request.headers)
    try:
        queued = data.model_dump()
        try:
            mqtt_queue.put_nowait(queued)
        except asyncio.QueueFull as exc:
            raise HTTPException(status_code=503, detail="Fila de telemetria cheia") from exc

        return {
            "status": "queued",
            "queue_size": mqtt_queue.qsize(),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("❌ Erro ao receber telemetria")
        raise HTTPException(status_code=500, detail="Erro interno ao processar telemetria.") from exc


@app.websocket("/ws/telemetry")
async def websocket_telemetry(websocket: WebSocket):
    """WebSocket para dashboard em tempo real."""
    allowed, _status, _detail = check_token(websocket.headers, settings.GATEWAY_TOKEN)
    if not allowed:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    client_queue: Queue = Queue(maxsize=100)
    websocket_clients.append(websocket)
    _ws_queues[websocket] = client_queue

    try:
        while True:
            data = await client_queue.get()
            await websocket.send_json(data)

    except Exception as e:
        logger.error(f"❌ Erro WebSocket: {e}")

    finally:
        _ws_queues.pop(websocket, None)
        if websocket in websocket_clients:
            websocket_clients.remove(websocket)
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            logger.debug("Falha ao fechar websocket de telemetria", exc_info=True)


@app.get("/health")
async def health_check():
    """Health check do gateway"""
    mqtt_ok = bool(mqtt_runtime.get("connected"))
    return {
        "status": "healthy" if mqtt_ok else "degraded",
        "queue_size": mqtt_queue.qsize(),
        "websocket_clients": len(websocket_clients),
        "mqtt": dict(mqtt_runtime),
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@app.get("/metrics")
async def get_metrics(device_id: str, request: Request, limit: int = 100):
    """Recuperar últimas N métricas de um dispositivo."""
    _guard(request.headers)
    if not device_id.strip():
        raise HTTPException(status_code=400, detail="device_id obrigatório.")
    if not 1 <= limit <= 1000:
        raise HTTPException(status_code=400, detail="limit deve estar entre 1 e 1000.")
    try:
        metrics = await db_client.get_metrics(device_id, limit=limit)
        return {
            "device_id": device_id,
            "count": len(metrics),
            "data": metrics,
        }

    except Exception as exc:
        logger.exception("❌ Erro ao recuperar métricas")
        raise HTTPException(status_code=500, detail="Erro interno ao recuperar métricas.") from exc


@app.post("/vectors/search")
async def search_vectors(query: str, request: Request, top_k: int = 5):
    """Buscar vetores similares no LanceDB (RAG)."""
    _guard(request.headers)
    clean_query = query.strip()
    if not clean_query:
        raise HTTPException(status_code=400, detail="query obrigatória.")
    if not 1 <= top_k <= 100:
        raise HTTPException(status_code=400, detail="top_k deve estar entre 1 e 100.")
    try:
        query_vector = await asyncio.to_thread(
            generate_embedding,
            {"query": clean_query},
            allow_fallback=False,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Serviço de embeddings indisponível.") from exc
    try:
        results = await db_client.search(query_vector, top_k=top_k)
        return {
            "query": clean_query,
            "top_k": top_k,
            "results": results,
        }

    except Exception as exc:
        logger.exception("❌ Erro ao buscar vetores")
        raise HTTPException(status_code=500, detail="Erro interno na busca vetorial.") from exc


_TEXT_KEYS = ("text", "message", "note", "query", "summary")


def extract_textual_event(parsed: Dict[str, Any]) -> str | None:
    """Devolve o texto do evento, se houver. Telemetria só numérica retorna None."""

    sources: list[Any] = [parsed]
    context = parsed.get("context")
    if isinstance(context, dict):
        sources.append(context)
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in _TEXT_KEYS:
            raw = source.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
    return None


def _embedding_dim() -> int:
    dim = int(getattr(settings, "EMBEDDING_DIM", 384) or 384)
    if dim < 1:
        raise RuntimeError("EMBEDDING_DIM configurada é inválida")
    return dim


def _assert_embedding_dim(vector: List[float]) -> List[float]:
    expected = _embedding_dim()
    if len(vector) != expected:
        raise RuntimeError(
            f"embedding com dimensão {len(vector)} diferente da configurada ({expected})"
        )
    return vector


async def process_batch(batch: List[Dict[str, Any]]) -> None:
    """
    Processar batch de telemetria no event loop.

    Telemetria numérica vai direto para a tabela de métricas.
    Embedding só é gerado para eventos textuais.
    """
    for data in batch:
        try:
            parsed = parse_telemetry_payload(data)
        except (ValidationError, TypeError, ValueError) as exc:
            logger.error("❌ Mensagem inválida descartada: %s", exc)
            continue
        try:
            await db_client.insert_metrics(parsed)
            text = extract_textual_event(parsed)
            if text:
                import uuid

                embedding = await asyncio.to_thread(
                    generate_embedding,
                    {"text": text},
                )
                await db_client.insert_vector(
                    {
                        "id": str(uuid.uuid4()),
                        "device_id": parsed["device_id"],
                        "timestamp": parsed["timestamp"],
                        "text": text,
                        "vector": embedding,
                        "metadata": json.dumps({"metrics": parsed["metrics"]}, ensure_ascii=False),
                    }
                )
            for client_queue in list(_ws_queues.values()):
                try:
                    client_queue.put_nowait(parsed)
                except asyncio.QueueFull:
                    pass
        except Exception as e:
            logger.error("❌ Erro ao processar mensagem: %s", e)
            raise


def extract_features(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extrair features relevantes da telemetria para RAG.
    
    Features:
    - Média móvel de batimentos (últimos 5 minutos)
    - Tendência de SpO2 (subindo/descendo)
    - Nível de atividade (sedentário/leve/moderado/intenso)
    - Padrão de sono (se aplicável)
    """
    metrics = data["metrics"]
    
    features = {
        "heart_rate_avg": metrics.get("heart_rate", 0),
        "spo2_trend": "stable",  # Calcular com histórico
        "activity_level": "unknown",  # Calcular com acelerômetro
        "battery_low": metrics.get("battery", 100) < 20,
        "steps_today": metrics.get("steps", 0)
    }
    
    return features


def _deterministic_fallback_embedding(text: str, dims: int | None = None) -> List[float]:
    if dims is None:
        dims = _embedding_dim()
    values: List[float] = []
    counter = 0
    while len(values) < dims:
        digest = hashlib.sha256(f"{counter}:{text}".encode("utf-8")).digest()
        for idx in range(0, len(digest), 4):
            if len(values) >= dims:
                break
            chunk = int.from_bytes(digest[idx : idx + 4], "big", signed=False)
            values.append((chunk / 0xFFFFFFFF) * 2.0 - 1.0)
        counter += 1
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def generate_embedding(features: Dict[str, Any], *, allow_fallback: bool = True) -> List[float]:
    """
    Gerar embedding de features via Ollama local (/api/embeddings).

    Quando ``allow_fallback=True`` (ingestão offline), degrada para projeção
    determinística normalizada de 384 dimensões se o Ollama não responder.
    """
    prompt = json.dumps(features, ensure_ascii=False, sort_keys=True)
    url = f"{settings.OLLAMA_HOST.rstrip('/')}/api/embeddings"
    try:
        response = httpx.post(
            url,
            json={"model": settings.OLLAMA_MODEL_EMBEDDING, "prompt": prompt},
            timeout=10.0,
        )
        response.raise_for_status()
        payload = response.json()
        raw = payload.get("embedding")
        if not isinstance(raw, list) or not raw:
            raise ValueError("Resposta Ollama sem campo 'embedding' válido.")
        return _assert_embedding_dim([float(x) for x in raw])
    except Exception as exc:
        if isinstance(exc, RuntimeError) and "dimensão" in str(exc):
            raise
        if not allow_fallback:
            raise RuntimeError(f"Falha ao gerar embedding no Ollama: {exc}") from exc
        logger.warning("Ollama embeddings indisponível (%s); usando fallback determinístico.", type(exc).__name__)
        return _assert_embedding_dim(_deterministic_fallback_embedding(prompt))


def main() -> None:
    """Sobe o gateway só no host configurado. O padrão é 127.0.0.1."""

    import uvicorn

    uvicorn.run(app, host=settings.FASTAPI_HOST, port=settings.FASTAPI_PORT)


if __name__ == "__main__":
    main()
