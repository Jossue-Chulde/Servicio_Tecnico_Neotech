from fastapi import FastAPI
import json
import ollama
import os
import base64

app = FastAPI()

# Función para buscar en tu archivo de precios (usada por analizar_y_diagnosticar)
def buscar_en_conocimiento(aparato_detectado, falla_usuario):
    ruta_archivo = os.path.join(os.path.dirname(__file__), 'conocimiento.json')
    with open(ruta_archivo, 'r', encoding='utf-8') as f:
        data = json.load(f)

    for servicio in data['servicios']:
        if servicio['aparato'].lower() in aparato_detectado.lower():
            if falla_usuario.lower() in servicio['descripcion'].lower():
                return servicio

    return None


# Busca, dentro de una respuesta LIBRE de LLaVA (que puede venir con frases,
# puntuación o texto de más), si aparece el nombre de algún aparato conocido.
# Esto reemplaza la exigencia de que LLaVA responda EXACTAMENTE una palabra o
# EXACTAMENTE "ERROR_IMAGEN", porque en la práctica no siempre lo hace.
def extraer_aparato_conocido(respuesta_ia):
    ruta_archivo = os.path.join(os.path.dirname(__file__), 'conocimiento.json')
    with open(ruta_archivo, 'r', encoding='utf-8') as f:
        data = json.load(f)

    texto = respuesta_ia.lower()

    # Nombres únicos, ordenados del más largo al más corto para que
    # "tv led" no quede tapado por una coincidencia parcial de "tv".
    nombres = sorted(
        {s['aparato'] for s in data['servicios']},
        key=len,
        reverse=True
    )

    for nombre in nombres:
        if nombre.lower() in texto:
            return nombre

    return None


# Búsqueda flexible en el JSON para el chat de texto (usada por /chat)
def buscar_coincidencias_texto(pregunta):
    ruta_archivo = os.path.join(os.path.dirname(__file__), 'conocimiento.json')
    with open(ruta_archivo, 'r', encoding='utf-8') as f:
        data = json.load(f)

    pregunta_lower = pregunta.lower()
    coincidencias = []

    for servicio in data['servicios']:
        if servicio['aparato'].lower() in pregunta_lower:
            coincidencias.append(servicio)

    return coincidencias


@app.post("/chat")
async def chat(data: dict):
    pregunta = data.get("pregunta", "")
    aparato_detectado = data.get("aparato_detectado")  # viene del análisis de imagen previo, si existe

    if not pregunta:
        return {"respuesta": "No recibí ninguna pregunta."}

    coincidencias = buscar_coincidencias_texto(pregunta)

    if coincidencias:
        contexto = "\n".join(
            [f"- {c['aparato']}: {c['descripcion']} -> {c['precio']}" for c in coincidencias]
        )
    else:
        contexto = "No se encontraron precios exactos relacionados en la base de datos del taller."

    if aparato_detectado and aparato_detectado != "Desconocido":
        # Ya sabemos el tipo de aparato Y ya tenemos la foto (fue esa misma foto la que
        # se usó para detectarlo). NO hay que volver a pedir ni el tipo de aparato ni la foto.
        contexto_aparato = (
            f"IMPORTANTE: el sistema YA detectó, a partir de una foto que el usuario ya subió, "
            f"que el aparato es: {aparato_detectado}. Esa misma foto YA quedó guardada en el sistema "
            f"y se usará automáticamente para el registro del ingreso. NO vuelvas a preguntar el tipo "
            f"de aparato NI pidas una nueva foto, ambos datos ya están resueltos. Si te preguntan qué "
            f"datos faltan para el ingreso, la lista de 5 puntos queda reducida a SOLO 3: "
            f"1) nombre y teléfono del cliente, 2) marca y modelo del aparato, 3) descripción de la falla."
        )
    else:
        contexto_aparato = (
            "Todavía no se ha detectado ningún aparato por imagen en esta conversación, así que si "
            "preguntan qué datos faltan para el ingreso, incluye que primero se necesita una foto del equipo."
        )

    prompt = (
        f"Eres el asistente técnico del taller Neotech. "
        f"Responde de forma breve y directa a un técnico del taller. "
        f"IMPORTANTE: para registrar el ingreso de un equipo en el sistema, los ÚNICOS datos que se necesitan son: "
        f"1) nombre y teléfono del cliente, "
        f"2) tipo de aparato, "
        f"3) marca y modelo, "
        f"4) descripción de la falla reportada, "
        f"5) una foto del aparato. "
        f"El ID del cliente NUNCA se le pide a nadie: el sistema lo asigna automáticamente, o reutiliza el de un "
        f"cliente ya existente buscándolo por su teléfono. No existen otros campos en el sistema (no hay código "
        f"de usuario, no hay tipo de conexión, no hay número de serie, y nunca se pide un ID manualmente). "
        f"{contexto_aparato} "
        f"Si te preguntan qué datos se necesitan para un ingreso, responde ÚNICAMENTE con la lista de datos que de verdad faltan, sin inventar nada más. "
        f"Usa esta información de precios si la pregunta es sobre una falla o presupuesto específico:\n{contexto}\n\n"
        f"Pregunta del técnico: {pregunta}"
    )

    response = ollama.chat(
        model='llava',
        messages=[{
            'role': 'user',
            'content': prompt
        }]
    )

    return {"respuesta": response['message']['content'].strip()}


# Devuelve la lista de nombres de aparatos en español (sin duplicar los
# equivalentes en inglés) para dársela a LLaVA como opciones cerradas.
def nombres_aparatos_espanol():
    ruta_archivo = os.path.join(os.path.dirname(__file__), 'conocimiento.json')
    with open(ruta_archivo, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # Los aparatos en español son los que tienen tilde/ñ o coinciden con
    # nuestra lista conocida; más simple: usamos el diccionario fijo de
    # nombres en español que ya usa tu conocimiento.json.
    nombres_es = [
        "TV LED", "Microondas", "Consola Videojuegos", "Laptop/PC",
        "Planchas", "Freidora de aire", "Hervidor eléctrico",
        "Cafeteras eléctricas", "Mando Videojuego", "Licuadora"
    ]
    return nombres_es


@app.post("/analizar_y_diagnosticar")
async def analizar_y_diagnosticar(data: dict):
    ruta_imagen = data.get("ruta_imagen")
    falla_reportada = data.get("falla") or ""

    with open(ruta_imagen, "rb") as image_file:
        img_bytes = base64.b64encode(image_file.read()).decode('utf-8')

    opciones = nombres_aparatos_espanol()
    lista_opciones = ", ".join(opciones)

    response_vision = ollama.chat(
        model='llava',
        messages=[{
            'role': 'user',
            'content': (
                f"Estas son las únicas categorías de aparatos que reparamos en el taller: {lista_opciones}. "
                f"Mira la imagen y decide cuál de esas categorías es la que más se parece al aparato principal que aparece en la foto, "
                f"aunque tenga objetos adicionales alrededor (comida, accesorios, empaques, etc). "
                f"Responde ÚNICAMENTE con el nombre exacto de UNA de esas categorías, tal como está escrita en la lista. "
                f"Si de verdad no se parece a ninguna de esas categorías, responde ÚNICAMENTE con la palabra: NINGUNO."
            ),
            'images': [img_bytes]
        }]
    )

    respuesta_cruda = response_vision['message']['content'].strip()

    # 1. Primero intentamos encontrar un nombre de aparato conocido DENTRO
    #    de lo que respondió LLaVA, sin importar si vino con texto extra.
    aparato_detectado = extraer_aparato_conocido(respuesta_cruda)

    # 2. Si no encontramos ningún aparato conocido, ahí sí lo tratamos
    #    como que la IA no pudo identificar nada (sea que dijo
    #    "ERROR_IMAGEN", "No", "No hay ningún aparato", etc.)
    if not aparato_detectado:
        print(f"[IA] Respuesta cruda sin aparato reconocible: {respuesta_cruda!r}")
        return {
            "aparato_detectado": "Desconocido",
            "mensaje": "La imagen subida no parece ser un aparato electrónico válido, o la IA no pudo identificarlo con claridad. Intenta con una foto más clara y de frente.",
            "presupuesto": None,
            "diagnostico": None
        }

    info_tecnica = buscar_en_conocimiento(aparato_detectado, falla_reportada)

    if info_tecnica:
        return {
            "aparato_detectado": aparato_detectado,
            "presupuesto": info_tecnica['precio'],
            "diagnostico": info_tecnica['descripcion']
        }
    else:
        return {
            "aparato_detectado": aparato_detectado,
            "mensaje": "Aparato identificado, pero no tengo precio registrado para esta falla."
        }