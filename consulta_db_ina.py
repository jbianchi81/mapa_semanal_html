import os
import requests
from datetime import datetime, timedelta
import json

# --- Carga Credenciales ---
config = json.load(open("config/credenciales.json"))

# --- Carga Configuración ---
config = json.load(open("config/settings.json"))

# --- CONFIGURACIÓN DE CREDENCIALES ---
USUARIO = config["usuario"]
PASSWORD = config["password"]

# --- URLs DE LA API ---
URL_LOGIN = "%s/login" % config["url"] 
URL_DATOS = "%s/getSeriesBySiteAndVar" % config["url"]

# --- RUTA DE SALIDA PARA EL JSON ---
RUTA_SALIDA_JSON = config["output"]

# --- MAPEO DE SERIES ID ---
MAPEO_SERIES = config["mapeo_series"]

# --- TABLA DE LÍMITES PARA ESTADOS HIDROLÓGICOS ---
LIMITES_ESTADOS = config["limites_estados"]

def formatear_numero(valor):
    """Convierte un decimal tipo 13043.5 a '13.043'"""
    if valor is None: return "S/D"
    return f"{int(valor):,}".replace(",", ".")

def calcular_estado(valor, series_id):
    """Devuelve el texto del estado según la lógica de rangos corregida."""
    if valor is None:
        return "S/D"
        
    if str(series_id) not in LIMITES_ESTADOS:
        return "Estado no definido"
        
    limites = LIMITES_ESTADOS[str(series_id)]
    
    # 1. Menor o igual al quiebre de aguas bajas
    if valor <= limites["bajas"]: 
        return "Aguas bajas"
        
    # 2. Rango entre bajas y medias bajas
    elif valor <= limites["mb"]: 
        return "Aguas medias bajas"
        
    # 3. Rango entre medias bajas y medias altas -> Todo esto es AGUAS MEDIAS
    elif valor <= limites["ma"]: 
        return "Aguas medias"
        
    # 4. Rango entre medias altas y altas
    elif valor <= limites["altas"]: 
        return "Aguas medias altas"
        
    # 5. Supera el quiebre de aguas altas
    else: 
        return "Aguas altas"

def obtener_ultimo_dato(sesion, series_id, str_inicio, str_fin):
    """Consulta la API y devuelve (valor_caudal, fecha_formateada)."""
    parametros = {
        "series_id": series_id, 
        "tipo": "puntual",
        "timestart": str_inicio,
        "timeend": str_fin,
        "includeProno": "false"
    }
    try:
        respuesta = sesion.get(URL_DATOS, params=parametros, timeout=10)
        respuesta.raise_for_status()
        datos = respuesta.json()
        
        if "observaciones" in datos and datos["observaciones"]:
            ultima_obs = datos["observaciones"][-1]
            valor_caudal = ultima_obs[2]
            fecha_cruda = ultima_obs[0][:10]
            fecha_obj = datetime.strptime(fecha_cruda, "%Y-%m-%d")
            return valor_caudal, fecha_obj.strftime("%d/%m/%Y")
    except Exception as e:
        print(f"Error al consultar serie {series_id}: {e}")
    
    return None, None

def combinar_estados(est_1, est_2):
    """Combina dos estados si son distintos, ej: 'Aguas medias / medias bajas'"""
    if est_1 == "S/D" or est_2 == "S/D": return est_1 if est_1 != "S/D" else est_2
    if est_1 == est_2: return f"{est_1}."
    
    # Limpiamos un poco para que no quede tan largo (quitamos el "Aguas" del segundo)
    est_2_limpio = est_2.replace("Aguas ", "")
    return f"{est_1} / {est_2_limpio}."

def generar_informe():
    sesion = requests.Session()
    print("Iniciando sesión en INA...")
    res_login = sesion.post(URL_LOGIN, params={"username": USUARIO, "password": PASSWORD})
    
    if res_login.json().get('message') != 'Auth success':
        print("Fallo en la autenticación. Revisá usuario y contraseña.")
        return
        
    fecha_hoy = datetime.now()
    fecha_fin = fecha_hoy + timedelta(days=1)
    fecha_inicio = fecha_hoy - timedelta(days=5)
    str_fin = fecha_fin.strftime("%Y-%m-%d")
    str_inicio = fecha_inicio.strftime("%Y-%m-%d")
    
    print(f"Descargando datos entre {str_inicio} y {str_fin}...\n")
    json_salida = {}
    fecha_real_mapa = None 
    
    for estacion, vars_id in MAPEO_SERIES.items():
        if "caudal" in vars_id:
            val, fecha = obtener_ultimo_dato(sesion, vars_id["caudal"], str_inicio, str_fin)
            estado = calcular_estado(val, vars_id["caudal"])
            texto = f"Caudal: {formatear_numero(val)} m3/s\nEstado: {estado}."
            if not fecha_real_mapa and fecha: fecha_real_mapa = fecha
                
        else: # Casos con Entrada/Salida (Represas)
            k_in, k_out = list(vars_id.keys())[0], list(vars_id.keys())[1]
            id_in, id_out = vars_id[k_in], vars_id[k_out]
            
            val_in, fecha = obtener_ultimo_dato(sesion, id_in, str_inicio, str_fin)
            val_out, _ = obtener_ultimo_dato(sesion, id_out, str_inicio, str_fin)
            
            estado_in = calcular_estado(val_in, id_in)
            estado_out = calcular_estado(val_out, id_out)
            estado_final = combinar_estados(estado_in, estado_out)
            
            texto = f"{k_in.capitalize()}: {formatear_numero(val_in)} m3/s\n{k_out.capitalize()}: {formatear_numero(val_out)} m3/s\nEstado: {estado_final}"
            if not fecha_real_mapa and fecha: fecha_real_mapa = fecha
            
        json_salida[estacion] = texto

    json_final = {"fecha": fecha_real_mapa or "Error: Sin datos"}
    json_final.update(json_salida)

    print("--- JSON GENERADO ---")
    print(json.dumps(json_final, indent=2, ensure_ascii=False))

    # --- GUARDADO AUTOMÁTICO EN LA RUTA SELECCIONADA ---
    try:
        # Nos aseguramos de que el directorio exista
        directorio = os.path.dirname(RUTA_SALIDA_JSON)
        if directorio and not os.path.exists(directorio):
            os.makedirs(directorio, exist_ok=True)
            
        # Escribimos el archivo JSON
        with open(RUTA_SALIDA_JSON, 'w', encoding='utf-8') as f:
            json.dump(json_final, f, indent=2, ensure_ascii=False)
        print(f"\n✅ Archivo guardado con éxito en: {RUTA_SALIDA_JSON}")
        
    except Exception as e:
        print(f"\n❌ Error al intentar guardar el archivo JSON: {e}")

if __name__ == "__main__":
    generar_informe()