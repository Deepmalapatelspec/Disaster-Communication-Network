"""Bluetooth Classic SPP bridge for the Disaster Communication Network.

Reads newline-delimited JSON packets from a Windows virtual COM port (the
"Standard Serial over Bluetooth link" device) and forwards valid packets to
the existing FastAPI ingress endpoint. This keeps the current backend,
deduplication, priority classification, and SOS behaviour fully intact.

Usage:
    python -m app.bluetooth_bridge --port COM3
"""

import argparse
import json
import logging
import sys
import time
from typing import Any, Dict, Optional

import httpx

try:
    import serial
except ImportError:  # pragma: no cover - handled at runtime with a clear message
    serial = None  # type: ignore[assignment]

DEFAULT_API_URL = "http://127.0.0.1:8000/api/v1/ingress/packet"
DEFAULT_BAUD = 9600
DEFAULT_RECONNECT_DELAY = 2.0

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("dcn.bluetooth_bridge")


def parse_packet(line: str) -> Optional[Dict[str, Any]]:
    """Parse and validate a single newline-delimited JSON packet.

    Returns a dict ready to POST to the ingress endpoint, or None if the line
    is empty, not valid JSON, or missing required fields.
    """
    text = line.strip()
    if not text:
        return None

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.warning("Skipping non-JSON line: %s (error: %s)", text[:80], exc)
        return None

    if not isinstance(data, dict):
        logger.warning("Skipping packet: expected a JSON object, got %s", type(data).__name__)
        return None

    sender_id = str(data.get("sender_id", "")).strip()
    message = str(data.get("message", "")).strip()
    if not sender_id:
        logger.warning("Skipping packet: missing sender_id")
        return None
    if not message:
        logger.warning("Skipping packet: missing message")
        return None

    packet: Dict[str, Any] = {
        "sender_id": sender_id,
        "message": message,
    }

    # timestamp is optional on the wire; the backend defaults it if absent.
    if "timestamp" in data and data["timestamp"] is not None:
        try:
            packet["timestamp"] = float(data["timestamp"])
        except (TypeError, ValueError):
            logger.warning("Skipping packet: timestamp is not a number")
            return None

    for field in ("latitude", "longitude"):
        if field in data and data[field] is not None:
            try:
                packet[field] = float(data[field])
            except (TypeError, ValueError):
                logger.warning("Skipping packet: %s is not a number", field)
                return None

    if "is_sos_button" in data and data["is_sos_button"] is not None:
        if isinstance(data["is_sos_button"], bool):
            packet["is_sos_button"] = data["is_sos_button"]
        else:
            packet["is_sos_button"] = bool(data["is_sos_button"])

    return packet


def post_packet(client: httpx.Client, api_url: str, packet: Dict[str, Any]) -> None:
    """Forward a validated packet to the FastAPI ingress endpoint."""
    try:
        response = client.post(api_url, json=packet)
    except httpx.RequestError as exc:
        logger.error("Failed to reach backend: %s", exc)
        return

    if response.status_code == 201:
        body = response.json()
        status = body.get("status", "PROCESSED")
        if status == "DISCARDED":
            logger.info("Discarded: %s", body.get("reason", "duplicate"))
        else:
            logger.info(
                "Stored: %s (priority=%s)",
                body.get("packet_id", "new packet"),
                (body.get("triage_info") or {}).get("priority_label", "?"),
            )
    else:
        detail = response.json().get("detail", f"HTTP {response.status_code}")
        logger.error("Backend rejected packet (%s): %s", response.status_code, detail)


def run_bridge(port: str, baud: int, api_url: str, reconnect_delay: float) -> int:
    """Open the COM port and forward packets until interrupted."""
    if serial is None:
        logger.error("pyserial is not installed. Run: pip install -r requirements.txt")
        return 2

    while True:
        try:
            logger.info("Opening %s @ %s baud…", port, baud)
            with serial.Serial(port, baud, timeout=1) as ser, httpx.Client(timeout=10) as client:
                logger.info("Connected. Forwarding packets to %s", api_url)
                while True:
                    line = ser.readline().decode("utf-8", errors="replace")
                    if not line:
                        continue
                    packet = parse_packet(line)
                    if packet is not None:
                        post_packet(client, api_url, packet)
        except serial.SerialException as exc:
            logger.error("Serial port error: %s", exc)
        except KeyboardInterrupt:
            logger.info("Bridge stopped by user.")
            return 0
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected error: %s", exc)

        logger.info("Reconnecting in %.1f seconds…", reconnect_delay)
        try:
            time.sleep(reconnect_delay)
        except KeyboardInterrupt:
            logger.info("Bridge stopped by user.")
            return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Bluetooth SPP → DCN gateway bridge")
    parser.add_argument("--port", required=True, help="Bluetooth SPP COM port (e.g. COM3)")
    parser.add_argument("--baud", type=int, default=DEFAULT_BAUD, help=f"Baud rate (default: {DEFAULT_BAUD})")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help=f"Ingress API URL (default: {DEFAULT_API_URL})")
    parser.add_argument(
        "--reconnect-delay",
        type=float,
        default=DEFAULT_RECONNECT_DELAY,
        help=f"Seconds to wait before reconnecting on error (default: {DEFAULT_RECONNECT_DELAY})",
    )
    return parser


def main(argv: Optional[list] = None) -> int:
    args = build_parser().parse_args(argv)
    return run_bridge(args.port, args.baud, args.api_url, args.reconnect_delay)


if __name__ == "__main__":
    sys.exit(main())
