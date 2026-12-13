NEXT3 — MODELOS APRENDIDOS

Esta entrega no contiene pesos de producción entrenados: el historial recibido
no permite certificar las filas bajo el contrato temporal V3.

1. Exporta observaciones V3 válidas con tools/export_training_v3.py.
2. Entrena con tools/train_probabilistic.py DATA.jsonl --report RESULTADO.json.
3. El artefacto predeterminado es models/probabilistic_model.json.

El ajuste requiere partidos distintos en TRAIN, CALIBRATION y TEST,
con etiquetas finales disponibles después de las características.
Cada rama limita liga/temporada/fase/minuto y disponibilidad de xG.
Un artefacto inválido, futuro o fuera de ámbito no se utiliza como aprendido.
Un calibrador ajustado offline no equivale a validación prospectiva.
Master conserva NO_BET; no hay promoción automática de modelos.

El módulo neural antiguo permanece sólo por compatibilidad SHADOW.
No se entrega un neural_shadow.json ni se atribuye evidencia a pesos inexistentes.
