# Informe técnico de JHONNY ELITE 3.4.0

Versión `3.4.0-FINAL-SHADOW`. La base de trabajo fue la distribución íntegra 3.3.0 y los dos cortes del Total Intelligence Audit. El paquete tiene una sola aplicación FastAPI, una sola identidad de versión y un solo proceso principal. Las señales oficiales están deshabilitadas.

## Causas verificadas y correcciones

| Hallazgo de 3.3.0 | Corrección en 3.4.0 | Evidencia |
|---|---|---|
| La comprobación se retiraba de la cola en memoria al comenzar la consulta. Otro ciclo podía congelar mientras esperaba la red. | La comprobación se conserva en SQLite durante toda la operación. Master y la transacción de congelamiento verifican el bloqueo. Si se cancela el proceso, el reinicio recupera la tarea. | Regresión con la red detenida, segundo ciclo, cancelación y reanudación. |
| Una tarea de alineaciones podía volver a guardar el partido que leyó antes de la respuesta. | `match_state.py`, `storage.py` y `engine.py` separan marcador y reloj de alineaciones, investigación, estadísticas y cuotas. Las actualizaciones cotejan identidad, reloj y orden de observación. | Se registra el nuevo 3–0 en el 82′ durante la espera. La alineación llega después y el 3–0 permanece. La comprobación queda obsoleta para el partido cambiado. |
| Las vías periódica y de enriquecimiento podían congelar sin la misma evidencia. | `coordination.py` emite la autorización por cerebro. `event_ledger.py` coteja la huella del partido, la última captura, el análisis persistido, la versión y el límite de seis señales activas. | Pruebas de congelamiento, avance provisional, deduplicación y reentrada. |
| FT podía registrar `REASSESS_FT` y mantener una alta probabilidad de estabilidad. | Se bloquea la admisión de FT ante peligro bilateral corroborado, reacción ofensiva medida del equipo que pierde u observación vigente de revisión de gol o expulsión. El escáner prioriza la siguiente captura dentro del mismo presupuesto. La reevaluación vuelve a aplicar la regla a la evidencia actual. | En el minuto 81 del fixture 1652895, el aumento de remates en el área y el xG habrían retenido el FT de 0,71218 antes del 3–0. |
| En los 55 contratos de 3.3.0 examinados faltaba una revisión vigente al congelar. | `openai_review.py` distingue identidad de evidencia y SHA del expediente exacto. SQLite vincula llamada, expediente, respuesta validada, consumo y veredicto. La vigencia se limita a 180 segundos y se revoca ante cambios materiales. Una espera acotada y las reglas de Master permiten resolver en local donde corresponde. | Respuesta HTTP simulada con referencias válidas. Master la aplicó en una entrada cuyo expediente e identificadores se verificaron desde SQLite. |
| La selección fija de córners precedía a la consulta de cuotas y el observador omitía ese cerebro. | `markets.py` verifica partido, familia, periodo, selección, línea y tiempo del proveedor. Master puede esperar brevemente la consulta dentro de presupuesto. El contrato de referencia se conserva y cada oferta exacta compatible se congela en paralelo en SHADOW. El observador incorpora CÓRNERS y guarda su liquidación por línea. | Regresiones de oferta de otro partido, periodo equivocado, demora y sello antes del cierre. |
| El corte inaugural del panel mezclaba contratos de versiones distintas. | `evaluation_v32.py`, `event_ledger.py`, `app.py` y el panel filtran por la versión grabada en el contrato. La primera entrada se calcula por partido, cerebro y versión. Los estados provisionales se muestran con su minuto. | La base migrada conserva 66 contratos. El filtro de 3.3.0 devuelve 55 y la cohorte nueva comienza vacía. |
| Los lotes vacíos de Recovery y las respuestas globales de cuotas ocupaban espacio sin aportar un expediente adicional. | Recovery crea lotes al persistir un grupo y registra el motivo de admisión. Las cuotas nuevas se archivan con compresión reversible y deduplicación por SHA-256. Las observaciones y su procedencia se conservan. | Una muestra técnica sintética de 511.465 bytes produjo un bloque de 38.355 bytes. Diez recepciones idénticas conservaron diez referencias y un bloque. |
| La matriz de arquitectura repetía 199 descripciones genéricas. | El informe asigna efectos por ruta, entradas, salidas, referencias y fuentes de prueba. Distingue actividad atribuible de conexiones y funciones inferidas del código. | Generación y descarga desde el panel. Inventario, diagramas, SQLite, mapas y evidencias verificados. |

Se mantienen los escaneos internos de 30 segundos, el límite predeterminado de 7.500 llamadas diarias, la reserva configurada y el presupuesto separado de OpenAI. Las reglas excluyen competiciones fuera del catálogo autorizado. Los campos desconocidos se conservan como tales y las ventanas temporales dependen de capturas bilaterales compatibles. API-Football generalmente informa la recepción y el minuto del partido con mayor precisión que la hora exacta de cada evento.

## Evaluación histórica por versión

Las cifras corresponden al segundo corte de **3.3.0**. Las 11 entradas de la versión anterior se conservan aparte. En total, los 55 contratos nuevos corresponden a 24 partidos, con 30 aciertos, 8 fallos y 17 pendientes en ese corte. Se ponderó cada partido por igual dentro de cada cerebro para Brier y Log Loss.

| Cerebro | Aciertos | Fallos | Pendientes | Partidos | Reentradas | Brier | Log Loss |
|---|---:|---:|---:|---:|---:|---:|---:|
| GOLES | 16 | 1 | 9 | 16 | 10 | 0,0850 | 0,3165 |
| FT | 3 | 7 | 4 | 12 | 2 | 0,4010 | 1,0424 |
| CÓRNERS | 11 | 0 | 4 | 11 | 4 | 0,0275 | 0,1454 |

En FT, los 14 contratos tenían `REASSESS_FT`. La regla nueva habría retenido tres para comprobar, de los cuales dos fallaron y uno acertó. Los otros cinco fallos cerrados muestran que la regla cubre un subconjunto del problema. En los seis contratos con una proyección táctica pareada, repartidos en cinco partidos, el Brier pasó de 0,3635 a 0,3663 y Log Loss de 0,9584 a 0,9683. Se conserva la probabilidad de referencia. El efecto de reanalizar después de la retención requiere observación prospectiva.

GOLES conserva el contrato hasta el final reglamentario y registra pronósticos de 5, 10 y 15 minutos como eventos distintos dentro del mismo tiempo. Se evalúa el intervalo hasta el siguiente gol con cronología reconciliada. Los goles en el mismo minuto de entrada o en el límite exacto de la ventana tienen orden incierto. Las medidas siguientes corresponden a la alternativa xG que ya se selló de forma prospectiva en 3.3.0 y pudo reconstruirse en el corte.

| Ventana | Pares | Partidos | Brier de referencia | Brier xG | Log Loss de referencia | Log Loss xG |
|---|---:|---:|---:|---:|---:|---:|
| 5 min | 15 | 8 | 0,0525 | 0,0564 | 0,2372 | 0,2469 |
| 10 min | 12 | 8 | 0,1257 | 0,1123 | 0,4294 | 0,3948 |
| 15 min | 11 | 8 | 0,2527 | 0,2313 | 0,6989 | 0,6577 |

La hipótesis nueva de presión bilateral usa cambios en remates a puerta, remates en el área y xG disponible. Su cálculo aprovecha ventanas disjuntas y se suspende ante inestabilidad reciente del marcador. Los expedientes históricos disponibles carecen de enlaces exactos suficientes para puntuarla. Para CÓRNERS faltaban cuotas exactas a la entrada en los 15 contratos de la muestra. Quedan por demostrar la utilidad de seleccionar una línea de mercado, la calibración de FT, la mejora predictiva de 3.4.0 y el efecto de OpenAI sobre los resultados.

El comando siguiente reproduce los conteos y las comparaciones a partir del diagnóstico histórico extraído. Los datos del diagnóstico del usuario permanecen en su instalación.

```text
python tools/replay_release.py RUTA_DEL_DIAGNOSTICO/EVIDENCIA --release 3.3.0-FINAL-SHADOW
```

## Captura, resultados e informes

- El panel separa pronóstico activo, meta provisional, hipótesis rota provisional, revisión del proveedor y certificación. La certificación de CÓRNERS requiere estadísticas después del final reglamentario y una fuente compatible. Los conflictos con el marcador de entrada deben quedar en comprobación. Cuando existe una liquidación revisada se conserva el contrato inicial y la revisión queda registrada.
- El generador se ejecuta desde `GENERAR_INFORME.bat` y desde el botón del panel. El ZIP incluye índices por contrato, expedientes ejemplares de aciertos, fallos y descartes cuando hay evidencia, resultados cronológicos, estado de RecoveryAI, tráfico, tamaño y fallos localizados. Para forzar el expediente de un partido se admite `--fixture`. El alcance de las trazas, errores y expedientes se indica en el propio informe.
- La huella distingue el expediente exacto enviado de la evidencia material que debe seguir vigente para aplicar la revisión. La validación de referencias comprueba que la respuesta cita los campos transmitidos. La utilidad se medirá sobre desenlaces comparables antes de atribuir mejoras a OpenAI.
- El archivo global de cuotas del último corte de 3.3.0 acumulaba 88.599.250 bytes crudos en 232 respuestas. El ahorro medido en el ensayo sintético corresponde a los bloques de cuota. La reducción real de crecimiento, RAM y CPU requiere mediciones de 3.4.0 en Windows LIVE. El archivo previo de SQLite sigue disponible para auditoría.

## Migración y limpieza

El manifiesto indica el contenido íntegro de una sola distribución. El paquete consolida el informe en `tools/diagnostic_core_r5.py`, `tools/audit_architecture.py` y `tools/audit_evidence.py` y reutiliza el mismo generador desde el instalador y el panel. El estado del partido pasa por el escritor común. Se retiró del ciclo la consulta redundante de cuotas y la carga automática de artefactos del entrenador. Se conservaron las herramientas que leen contratos históricos y las referencias de modelos por compatibilidad. Los nombres internos con sufijos históricos identifican formatos de datos vigentes.

Al preparar la distribución se excluyeron instaladores anteriores, reparadores acumulados, informes de otras versiones, código temporal, bases del usuario, WAL, SHM, configuraciones privadas, dependencias instaladas y cachés. La migración importa los datos por la API de respaldo de SQLite. Si cambia la carpeta de instalación, copia las bases de investigación con su procedencia a `data/research-history` e inscribe las capturas nuevas en la cohorte de la ubicación actual. Una actualización en la misma instalación respalda los archivos del programa y las bases encontradas. Puede revertir el código ante un fallo y conserva los fondos originales.

## Criterios para una futura promoción

La versión desplegada permanece en SHADOW. La evaluación de cada cerebro debe usar su contrato exacto y probar su calibración con partidos disjuntos y en orden cronológico. El bloque de calibración requiere al menos diez partidos independientes y el de prueba al menos veinte, después del descarte de cierres que todavía eran futuros al corte. Brier y Log Loss deben mejorar frente a la referencia sobre el mismo conjunto, con cobertura reportada y sin concentrar el cambio en un solo partido. Para una promoción se requiere además una prueba prospectiva y autorización explícita por cerebro. La predicción de 5/10/15 minutos, las líneas alternativas de CÓRNERS y la estabilidad FT se evalúan por evento antes de comparar resultados.

## Alcance de las pruebas

- 549 pruebas aprobadas y dos subpruebas con datos sintéticos y respuestas locales. Cubren el filtro mundial, estadísticas, decisiones, presupuesto, vigencia, congelamiento, contratos, liquidación y observadores. La suite mostró dos advertencias de depreciación de dependencias.
- Prueba histórica de 55 contratos conservados de 3.3.0. Se aplicó el nuevo criterio de FT sin usar el resultado para generar una candidatura.
- Prueba de extremo a extremo en Chromium sobre una instalación limpia en Linux. Se verificaron el arranque, el selector de periodo, la versión evaluada, Actualizar y la descarga del diagnóstico.
- Actualización de una copia real de 3.3.0 con 66 contratos históricos importados para la prueba. Se preservaron la configuración, la base y el ejemplo de Recovery. La suite también prueba respaldo con WAL y reversión ante un fallo inducido.
- Pendientes de comprobación en destino. Ejecución nativa de los `.bat` en Windows, conexión con credenciales LIVE, latencia y consumo de recursos bajo carga, liquidación de los contratos que seguían abiertos en el corte y rendimiento prospectivo de los tres cerebros.
