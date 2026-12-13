# JHONNY ELITE NEXUS EXECUTIVE 1.0

Interfaz Nexus Executive 1.0 sobre motor **3.4.0-FINAL-SHADOW** y Total Intelligence Diagnostic 1.0. El motor, las reglas, modelos, scripts de Windows y pruebas previas conservan los hashes de la distribución base. El cambio funcional se concentra en el panel visual.

## Actualizar una instalación de Windows

1. Descarga el ZIP completo. Conserva tu carpeta de instalación y el ZIP hasta verificar el arranque.
2. En tu carpeta actual, ejecuta **DETENER_WINDOWS.bat** y espera a que termine.
3. Ejecuta **ACTUALIZAR_WINDOWS.bat**. Cuando te pida el paquete, introduce la ruta al ZIP completo.
4. Ejecuta **VERIFICAR_SISTEMA.bat**. Debe mostrar **3.4.0-FINAL-SHADOW** y la cantidad de archivos de la entrega indicada en el manifiesto.
5. Ejecuta **INICIAR_WINDOWS.bat**. En la barra lateral verás la identidad Nexus Executive.

El actualizador valida y respalda los archivos del programa y crea copias coherentes de SQLite antes de sustituir el software. La instalación mantiene la configuración privada en su ubicación. Si una interrupción deja una actualización pendiente, vuelve a abrir **ACTUALIZAR_WINDOWS.bat** para que se recupere la copia previa.

Para instalar en una carpeta nueva, extrae **JHONNY_ELITE_FINAL** y ejecuta **INSTALAR_Y_INICIAR_WINDOWS.bat**. Puedes indicar la carpeta anterior cuando el instalador pida importar configuración y datos. El instalador requiere Python 3.10 o posterior. El ZIP contiene .env.example como plantilla pública.

## Cambios del panel

| Ruta | Cambio |
| --- | --- |
| elite_next/templates/index.html | Cabecera compacta, marca Nexus, estado operativo, navegación plegable de doce vistas y expediente accesible. |
| elite_next/static/panel.css | Sistema visual compartido de cristal zafiro, bordes champagne, controles responsivos y capa de wallpaper independiente. |
| elite_next/static/panel.js | Navegación por URL, control de apariencia, filtros persistentes, expedientes y actualización de endpoints existentes por vista. |
| elite_next/static/panel_ui.js | Contenido especializado y presentación de capturas, contratos, revisión, calibración, diagnóstico y fondos. |
| elite_next/static/recovery.js | Carga del observador al visitar RecoveryAI y enlace al resumen JSON autorizado por el motor. |
| elite_next/static/style.css, elite_next/static/elite.css | Retirados después de consolidar los estilos activos en panel.css. recovery.css conserva estilos propios del observador. |
| elite_next/static/wallpapers/ | Seis imágenes previas y cinco PNG nuevos. Los once originales conservan sus bytes. |
| elite_next/static/wallpaper-thumbs/ | Once miniaturas derivadas para cargar la galería sin descargar todos los PNG de tamaño completo. |
| MANIFIESTO.json | SHA-256 de los archivos del programa, recursos y documentos de esta distribución. |

Las preferencias se guardan en este navegador y en la dirección local usada para abrir el panel. Se recupera la selección de fondo de la interfaz anterior si coincide con uno de los fondos instalados. La apariencia de fábrica usa Kakashi, brillo **100 %**, modo Ejecutivo y cristal al 28 % de transparencia. Puedes cambiar cada ajuste en **Configuración**.

## Comparación con las cinco maquetas

Cada vista tiene una toma a **1366 × 768** y otra a **1920 × 1080** en la aplicación DEMO. El sufijo del archivo indica la resolución. [Carpeta de capturas](../elite_next/static/capturas-nexus/)

| Referencia | Capturas | Correspondencia y adaptación |
| --- | --- | --- |
| 01_CENTRO_DE_MANDO | 01-inicio | Cabecera y lateral fijos, cuatro indicadores compactos, dos paneles apilados y espacio libre para arte a la derecha. Se presentan el estado del motor y sus contratos experimentales. |
| 02_GOLES_EXPEDIENTE | 03-goles | Barra del partido, selector de especialidad, panel bilateral, tres horizontes y evidencia junto a los estados de Master y OpenAI. El gráfico utiliza las tasas por ventanas verificadas que publica el motor. |
| 03_RESULTADOS_DIAGNOSTICO | 08-resultados_v3, 11-diagnostico | Filtros, tres tarjetas de cierre, tabla por cerebro y curva. Controles operativos, evidencia, progreso real por etapas y descarga del informe. |
| 04_FT_CORNERS_RECOVERY_APARIENCIA | 04-ft, 05-corners, 09-recovery, 12-fondos | FT muestra hipótesis, riesgo y reevaluación. CÓRNERS muestra suma bilateral, entrada y tabla de objetivos. Recovery muestra resúmenes por cohorte y evidencia local. La galería dispone de dos filas en escritorio y controles de apariencia independientes. |
| 05_ESCANER_MASTER_OPENAI_LABORATORIO | 02-envivo, 06-master, 07-openai, 10-laboratorio | Tabla y filtros del escáner, flujo de cuatro etapas de Master, ficha de revisión y presupuesto OpenAI, gráfico de fiabilidad y comparación de modelos. |

Las cinco referencias muestran una ilustración diurna que forma parte de sus composiciones. Entre los archivos de fondo independientes, Kakashi conserva la composición azul con el personaje a la derecha. Las capturas usan ese PNG exacto. El resto de fondos está disponible en la galería. La cabecera contiene controles del panel web. Las dimensiones son flexibles y las tablas extensas tienen desplazamiento propio.

## Alcance de los registros

- La barra distingue DEMO o LIVE de SHADOW. Las tasas, probabilidades y estados proceden de la API local.
- En Inicio los próximos encuentros aparecen si el motor publica un registro futuro con hora. Esta versión puede dejar esa tarjeta vacía por falta de horarios.
- RecoveryAI publica por cohorte los desenlaces y coberturas. Las observaciones individuales añaden el motivo guardado y el acceso a su expediente. La etiqueta individual requiere los registros del diagnóstico integral.
- Los puntos de fiabilidad requieren cierres evaluables. OpenAI muestra información de la revisión registrada y su vigencia cuando el partido y la respuesta pueden vincularse.
- La evaluación del rendimiento predictivo y de proveedores LIVE continúa dentro del mismo motor y protocolo SHADOW.

## Verificación técnica

- **Navegación Chromium en Linux con el servidor DEMO**. Doce vistas en 1366 × 768 y 1920 × 1080. Se revisaron las 24 capturas. Reflujo adicional a 1093 × 614, equivalente al espacio CSS aproximado de una pantalla de 1366 × 768 ampliada al 125 %, y a 390 × 760. Sin desbordamiento horizontal del documento.
- **Apariencia**. Once selecciones, miniaturas, vista previa, cancelar y aplicar. Persistencia tras recarga, modo plegado, tres modalidades, encuadre y restauración. Los cinco PNG nuevos coincidieron con los manifiestos de origen. En Inicio y CÓRNERS a 1672 × 941, la región libre de paneles dio diferencia máxima **0** por canal frente a cada PNG original.
- **Flujo habitual**. Escáner y filtros por servidor, reapertura de expedientes, retroceso sin perder posición, dos históricos, Actualizar, diagnóstico de tres días, progreso, descarga e integridad del ZIP del informe. Sin errores JavaScript ni tráfico a proveedores en la prueba DEMO.
- **Regresión**. Suite original ejecutada con python -B -m pytest -q tests. La prueba heredada test_five_background_choices_and_all_six_assets_preserved exige un selector HTML de exactamente cinco opciones y un directorio de exactamente seis fondos. La nueva aceptación comprueba los once fondos y los seis hashes anteriores. El archivo de pruebas heredado se conserva.
- **Conservación**. El ZIP es compatible con el verificador y el actualizador ya instalados. Las comprobaciones de Windows nativo y proveedores LIVE corresponden al equipo de destino.

| Comprobación | Resultado |
| --- | --- |
| Suite de 558 pruebas originales | 557 aprobadas, 2 subpruebas aprobadas, 2 avisos de dependencias y la aserción heredada sobre el selector anterior. |
| Integridad del paquete | 195 hashes, CRC y separación de archivos BAT y JSON comprobados con la distribución extraída. |
| Actualización sobre copia histórica | 66 contratos preservados, SQLite y respaldo íntegros, configuración de prueba idéntica. |
