from fastapi import FastAPI, status
import time

from app.models.schemas import MeshPacketRequest, PacketProcessResponse
from app.processing.priority_classifier import analyze_urgency
from app.processing.deduplication import PacketDeduplicator

app = FastAPI(
    title="Disaster Communication Network Gateway",
    version="1.0.0"
)

dedup_engine = PacketDeduplicator()

@app.get("/")
def health_check():
    return {"status": "ONLINE", "system": "Disaster Mesh Base Station Gateway"}

@app.post("/api/v1/ingress/packet", response_model=PacketProcessResponse, status_code=status.HTTP_201_CREATED)
def receive_mesh_packet(packet: MeshPacketRequest):
    is_dup, reason = dedup_engine.is_duplicate(
        sender_id=packet.sender_id,
        timestamp=packet.timestamp,
        content=packet.message,
        lat=packet.latitude,
        lon=packet.longitude
    )
    
    if is_dup:
        return PacketProcessResponse(
            status="DISCARDED",
            reason=f"Duplicate packet suppressed: {reason}"
        )

    urgency_result = analyze_urgency(
        message_text=packet.message,
        payload_metadata={"is_sos_button": packet.is_sos_button}
    )

    return PacketProcessResponse(
        status="PROCESSED",
        packet_id=f"PKT_{int(packet.timestamp)}_{packet.sender_id[-4:]}",
        triage_info=urgency_result
    )