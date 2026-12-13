# JHONNY ELITE — NEXUS CLOUD

Edición separada de la instalación de Windows. Usa el motor **3.4.1-FINAL-SHADOW**, sin cambiar sus modelos, los tres cerebros ni el historial en la PC. El servidor de Render ejecuta el motor y sirve dos vistas:

| Ruta | Uso |
|---|---|
| `/` | Monitor público. Abre desde un enlace sin cuenta ni instalación. Muestra el estado del motor, frescura y totales de actividad registrados cuando hay datos válidos. |
| `/panel` | NEXUS EXECUTIVE, tu centro de mando privado. Pide contraseña de dueño y permite consultar y actualizar el motor y generar diagnósticos desde el navegador. |

El motor corre en Render aunque cierres el panel, guardes el celular o apagues la PC. Si se interrumpe el proveedor, el monitor marca los datos como desactualizados y no muestra un marcador viejo como si fuera LIVE. El motor sigue en **SHADOW**, sin promoción ni señales oficiales. Los pronósticos subyacentes no se recalibraron en este trabajo.

## Antes de desplegar

- Necesitas GitHub y Render bajo tu control. Crea un **repositorio privado y nuevo**. Sube solo el contenido extraído de este ZIP con `render.yaml` en la raíz. **No subas tu .env, ZIP anterior, base real ni credenciales.** No necesitas que tu amigo abra GitHub.
- `render.yaml` declara un servicio **Starter de pago** y un disco de 5 GB. El plan gratuito puede dormir sin visitas y no permite ese disco. Render debe mostrarte el precio antes de crear el servicio. El disco persiste la base operativa y los archivos de investigación. El servicio no inicia si no encuentra el montaje necesario.
- Configurado para **una sola instancia / un solo proceso**. No arranques LIVE en Windows y en Render simultáneamente con la misma clave. La prueba DEMO no llama a API-Football ni a OpenAI.
- El enlace público está pensado para compartirse; cualquiera que lo reciba puede abrirlo. Por defecto no se publican equipos, marcadores, logos, cuotas, fuentes crudas ni historiales del proveedor. No es un sistema de invitaciones.

## Primera puesta en marcha, en DEMO

1. Conecta en Render el repositorio nuevo. Elige **New → Blueprint** y selecciona el repositorio que contiene `render.yaml`. Revisa el cobro de cómputo y almacenamiento. Publica solo después de aceptarlo.
2. Desde una terminal en la carpeta del proyecto, ejecuta `py -3 tools/cloud_owner_key.py` en Windows; en otro entorno, `python3 tools/cloud_owner_key.py`. La herramienta no llama a internet. Guarda la contraseña aleatoria en tu gestor de contraseñas. Copia **solo el valor de NEXUS_OWNER_PASSWORD_HASH** a las variables privadas de Render. No pegues ninguno de los dos en el repositorio ni en un chat.
3. El arranque en Render usa su URL HTTPS propia para el acceso. Si añades un dominio, configura `NEXUS_PUBLIC_ORIGIN` con el origen HTTPS que usarás realmente, sin ruta. Esa URL debe ser la que abras en el navegador.
4. Abre el dominio de Render sin ruta para comprobar el monitor. Abre `/panel` para iniciar sesión como dueño. Entra desde tu teléfono y prueba el botón **Actualizar** en DEMO. Abre luego otra pestaña privada, sin iniciar sesión, y comprueba que solo se puede consultar el monitor.
5. En Safari usa **Compartir → Añadir a pantalla de inicio**. En Android abre Chrome y usa **Instalar o crear acceso directo** si está disponible. Guarda `/panel`, no la página pública. El icono no confiere permisos: sigue siendo necesario iniciar sesión. No se crean copias sin conexión de los resultados privados.

## Paso a LIVE tras validar DEMO

1. Confirma los límites de tu plan de API-Football y conserva un respaldo local de la base. Si quieres llevar datos históricos, hay que acordar la importación privada antes del cambio; **este ZIP no incluye ni migra SQLite de Windows**. Si arrancas LIVE sin importar, la nube comienza un historial nuevo sin borrar el local.
2. Detén LIVE en tu PC. En Render guarda la clave en **Environment**, variable `JE_API_FOOTBALL_KEY`, y cambia `JE_MODE` a `live`. No cambies el modo dejando la variable vacía. Conserva `JE_OPENAI_ENABLED=false` mientras no quieras usar OpenAI. No se requiere la suscripción de ChatGPT para que funcione el motor.
3. Comprueba estado y frescura, consumo de consultas, latencia, RAM, espacio de SQLite y resultados con tu PC apagada. Reiniciar la web no debe borrar la base; sí reinicia las sesiones privadas. El plan elegido es un punto de partida, no una validación de capacidad con tu base.
4. Tu amigo recibe únicamente el dominio público. Si tu licencia y los derechos aplicables permiten **mostrar públicamente nombres de equipos y marcadores** desde tu uso de API-Football, puedes activar `NEXUS_PUBLIC_MATCHES=true`. Aun así no se publican cuotas, logos, expedientes ni feeds internos.
5. Conserva el respaldo de tu instalación de Windows. Para volver a correr LIVE en tu PC, detén antes el servicio en Render desde tu cuenta. No arranques dos motores con la misma clave.

## Diferencias frente al escritorio

- El botón de actualización vuelve a usar la cola de escaneo de NEXUS; nunca habilita oficialmente señales. Arranque, suspensión y administración del alojamiento se hacen desde tu cuenta de Render.
- Las sesiones de dueño vencen a las 12 horas o tras un reinicio; cerrar sesión las invalida. El acceso inicial usa una contraseña aleatoria de un solo dueño y no incorpora segundo factor. Acciones del panel requieren la sesión y una petición del origen correcto. Los visitantes no reciben credenciales, recursos privados ni diagnóstico.
- El diagnóstico nube genera el informe desde SQLite sin sondear endpoints privados en loopback. La carpeta de informes generados es temporal en Render y se puede regenerar. No se vuelve público.
- Los datos persistentes viven bajo `/var/data`, no en Git. El disco no sustituye un plan de copias; acuerda respaldos y ensaya la recuperación antes de usar el servidor como historial único.
- Este paquete permite **preparar** el despliegue. No se creó un repositorio externo, no se contrató Render, no se trasladaron claves ni se publicó LIVE en la cuenta del dueño.

Fuentes: [Blueprint de Render](https://render.com/docs/blueprint-spec), [Discos persistentes](https://render.com/docs/disks), [Límites gratuitos](https://render.com/docs/free), [términos de API-Football](https://www.api-football.com/terms).

## Verificación de esta entrega

- 490 pruebas de regresión y portal en el conjunto unittest, sin tráfico LIVE. Los tres casos nuevos se pueden ejecutar con `python tools/offline_test.py --pattern test_cloud_portal.py`. No se ejecutó la parte adicional que requiere pytest.
- Arranque real de Uvicorn en HTTPS local y en DEMO: entrada y salida del dueño, consultas públicas, actualización, manifiesto móvil y descarga protegida del diagnóstico. No validado aún en Safari/iPhone, Android real o Render.
- El ZIP excluye .env privado, bases, informes de pruebas temporales y claves. Se verificaron los 198 archivos de base y no se modificó el paquete 3.4.1 para Windows.
