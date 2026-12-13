import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware

from app.db import (
    count_messages,
    find_stored_duplicate,
    get_message_by_id,
    init_db,
    insert_message,
    list_messages,
)
from app.models.schemas import (
    MeshPacketRequest,
    PacketProcessResponse,
    SavedMessage,
    SavedMessageListResponse,
)
from app.processing.deduplication import PacketDeduplicator
from app.processing.priority_classifier import analyze_urgency


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
    except Exception as exc:
        raise RuntimeError(f"Failed to initialize database: {exc}") from exc
    yield


app = FastAPI(
    title="Disaster Communication Network Gateway",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:8080",
        "http://localhost:8080",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

dedup_engine = PacketDeduplicator()


def _packet_id_for(packet: MeshPacketRequest) -> str:
    suffix = packet.sender_id[-4:] if packet.sender_id else "UNKN"
    return f"PKT_{int(packet.timestamp)}_{suffix}"


@app.get("/")
def health_check():
    return {"status": "ONLINE", "system": "Disaster Mesh Base Station Gateway"}


@app.post("/api/v1/ingress/packet", response_model=PacketProcessResponse, status_code=status.HTTP_201_CREATED)
def receive_mesh_packet(packet: MeshPacketRequest):
    is_dup, reason = dedup_engine.find_duplicate(
        sender_id=packet.sender_id,
        timestamp=packet.timestamp,
        content=packet.message,
        lat=packet.latitude,
        lon=packet.longitude,
    )
    if is_dup:
        return PacketProcessResponse(
            status="DISCARDED",
            reason=f"Duplicate packet suppressed: {reason}",
        )

    try:
        stored_dup, stored_reason = find_stored_duplicate(
            sender_id=packet.sender_id,
            timestamp=packet.timestamp,
            content=packet.message,
            lat=packet.latitude,
            lon=packet.longitude,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Database lookup failed: {exc}",
        ) from exc

    if stored_dup:
        return PacketProcessResponse(
            status="DISCARDED",
            reason=f"Duplicate packet suppressed: {stored_reason}",
        )

    urgency_result = analyze_urgency(
        message_text=packet.message,
        payload_metadata={"is_sos_button": packet.is_sos_button},
    )
    packet_id = _packet_id_for(packet)

    try:
        insert_message(
            packet_id=packet_id,
            sender_id=packet.sender_id,
            timestamp=packet.timestamp,
            message=packet.message,
            latitude=packet.latitude,
            longitude=packet.longitude,
            is_sos_button=packet.is_sos_button,
            priority_label=urgency_result.get("priority_label"),
            processing_status="PROCESSED",
        )
    except sqlite3.IntegrityError:
        return PacketProcessResponse(
            status="DISCARDED",
            reason="Duplicate packet suppressed: EXACT_HASH_MATCH",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to store message: {exc}",
        ) from exc

    dedup_engine.remember(
        sender_id=packet.sender_id,
        timestamp=packet.timestamp,
        content=packet.message,
        lat=packet.latitude,
        lon=packet.longitude,
    )

    return PacketProcessResponse(
        status="PROCESSED",
        packet_id=packet_id,
        triage_info=urgency_result,
    )


@app.get("/api/v1/messages", response_model=SavedMessageListResponse)
def get_saved_messages(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    try:
        messages = list_messages(limit=limit, offset=offset)
        total = count_messages()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list messages: {exc}",
        ) from exc
    return SavedMessageListResponse(count=total, messages=messages)


@app.get("/api/v1/messages/{message_id}", response_model=SavedMessage)
def get_saved_message(message_id: int):
    if message_id < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="message_id must be a positive integer",
        )
    try:
        record = get_message_by_id(message_id)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to load message: {exc}",
        ) from exc
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Message {message_id} was not found",
        )
    return record
