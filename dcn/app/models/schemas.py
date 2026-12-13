from pydantic import BaseModel, Field
from typing import List, Optional
import time

class MeshPacketRequest(BaseModel):
    sender_id: str = Field(..., example="NODE_A8F4")
    timestamp: float = Field(default_factory=time.time)
    message: str = Field(..., example="Emergency assistance needed, severe bleeding")
    latitude: Optional[float] = Field(None, example=21.1901)
    longitude: Optional[float] = Field(None, example=81.2862)
    is_sos_button: bool = Field(False)

class TriageResponse(BaseModel):
    priority_level: int
    priority_label: str
    matched_flags: List[str]
    requires_immediate_dispatch: bool

class PacketProcessResponse(BaseModel):
    status: str
    packet_id: Optional[str] = None
    reason: Optional[str] = None
    triage_info: Optional[TriageResponse] = None


class SavedMessage(BaseModel):
    id: int
    packet_id: str
    sender_id: str
    timestamp: float
    message: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    is_sos_button: bool
    priority_label: Optional[str] = None
    processing_status: str


class SavedMessageListResponse(BaseModel):
    count: int
    messages: List[SavedMessage]