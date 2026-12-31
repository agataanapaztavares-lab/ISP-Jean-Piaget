"""Testes do endpoint de escalas (presets de módulos)."""
from __future__ import annotations


def test_list_schedule_presets(client):
    r = client.get("/api/schedule-presets")
    assert r.status_code == 200, r.text
    data = r.json()
    presets = data["presets"]
    assert len(presets) >= 1
    p = presets[0]
    assert p["id"] == "turno_por_modulos"
    assert p["name"] == "Turno por módulos"
    blocks = p["blocks"]
    assert len(blocks) == 9
    assert blocks[0] == {"start": "08:00", "end": "09:30"}
    assert blocks[1] == {"start": "09:40", "end": "11:10"}
    assert blocks[2] == {"start": "11:20", "end": "12:50"}
    assert blocks[-1] == {"start": "20:40", "end": "22:10"}
