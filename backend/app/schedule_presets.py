"""Escalas de trabalho pré-definidas (preset de módulos).

Cada preset é uma sequência de blocos (start/end em "HH:MM") que podem ser
aplicados como vários registos de WorkSchedule para um trabalhador.
"""


PRESETS = [
    {
        "id": "turno_por_modulos",
        "name": "Turno por módulos",
        "blocks": [
            ("08:00", "09:30"),
            ("09:40", "11:10"),
            ("11:20", "12:50"),
            ("12:50", "14:20"),
            ("14:25", "15:55"),
            ("16:00", "17:30"),
            ("17:30", "19:00"),
            ("19:05", "20:35"),
            ("20:40", "22:10"),
        ],
    },
]
