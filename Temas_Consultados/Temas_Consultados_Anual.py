# -*- coding: utf-8 -*-
"""
Temas Consultados ANUAL (YTD) - Ranking top 10 de categorias

Corre el mismo pipeline que Temas_Consultados.py pero sobre TODO el año
en curso: desde el 1 de enero hasta HOY (fecha del sistema).

NO hace comparaciones mes vs mes. Solo genera el ranking top 10.

Reutiliza la logica del script mensual (importa CATEGORIAS, limpieza,
clasificacion, etc.) - si cambia algo alli, se refleja aca automaticamente.

Genera:
  - output/temas_consultados_anual_<anio>.csv        Dataset crudo limpio
  - output/conteo_categorias_anual_<anio>.xlsx       Conteo total por categoria
  - output/ranking_temas_consultados_anual_<anio>.txt   Ranking top 10 para el tablero
  - output/ranking_temas_consultados_anual_<anio>.xlsx  Ranking en formato template
"""

import os
import sys
import pandas as pd
from datetime import date, datetime

# Reutilizo todo lo posible del script mensual
from Temas_Consultados import (
    CONFIG,
    CATEGORIAS_EXCLUIR_DEL_RANKING,
    ORDEN_PRIORIDAD,
    TOP_N_RANKING,
    log,
    step,
    check_aws_credentials,
    ejecutar_query,
    build_query,
    procesar_df,
    construir_ranking_texto,
    generar_excel_ranking,
    aplicar_variante_sin_ambiguas,
    aplicar_clasificacion_ampliada,
)


def main():
    # ── Variante: sacar palabras clave ambiguas ──────────────────────────────
    # Uso:  python Temas_Consultados_Anual.py --sin-ayuda
    #
    # Saca "ayuda" de 'Interaccion Humana (Chatear)'. Esa palabra arrastra un
    # 28% de falsos positivos (ver PALABRAS_AMBIGUAS en Temas_Consultados.py),
    # sobre todo "ayudas tramitar certificado", que son subsidios.
    #
    # Los archivos de salida llevan sufijo _sin_ayuda para NO pisar los de la
    # version estandar: asi se pueden comparar las dos.
    sin_ayuda = '--sin-ayuda' in sys.argv

    # ── Fecha de corte ───────────────────────────────────────────────────────
    # Uso:  python Temas_Consultados_Anual.py --hasta 2026-10-14
    #
    # Sin el flag usa date.today(), que es practico pero NO es reproducible:
    # correr el mismo reporte dos dias distintos da numeros distintos, y
    # despues no se puede explicar la diferencia.
    #
    # Con --hasta la corrida queda clavada a una fecha y se puede repetir
    # cuantas veces haga falta dando siempre lo mismo.
    fecha_corte = None
    if '--hasta' in sys.argv:
        try:
            valor = sys.argv[sys.argv.index('--hasta') + 1]
            fecha_corte = datetime.strptime(valor, '%Y-%m-%d').date()
        except (IndexError, ValueError):
            log("[ERROR] --hasta necesita una fecha valida en formato YYYY-MM-DD")
            log("        Ejemplo: python Temas_Consultados_Anual.py --hasta 2026-10-14")
            return

    # ── Fecha de inicio ──────────────────────────────────────────────────────
    # Uso:  python Temas_Consultados_Anual.py --desde 2026-07-01
    #
    # Sin el flag arranca el 1 de enero del año de la fecha de corte (que es
    # el caso YTD habitual). Con --desde se puede pedir cualquier ventana:
    # "de julio a la fecha", un trimestre, un semestre.
    fecha_desde = None
    if '--desde' in sys.argv:
        try:
            valor = sys.argv[sys.argv.index('--desde') + 1]
            fecha_desde = datetime.strptime(valor, '%Y-%m-%d').date()
        except (IndexError, ValueError):
            log("[ERROR] --desde necesita una fecha valida en formato YYYY-MM-DD")
            log("        Ejemplo: python Temas_Consultados_Anual.py --desde 2026-07-01")
            return

    # ── Clasificacion ampliada ───────────────────────────────────────────────
    # Uso:  python Temas_Consultados_Anual.py --clasificacion-ampliada
    #
    # Activa la revision de nov-2026 (ver PALABRAS_AMPLIADAS en
    # Temas_Consultados.py): crea 'Higiene Urbana' separandola de 'Tramites y
    # Reclamos', y completa las palabras que faltaban en Turismo e Impuestos.
    #
    # NO se aplica por defecto: el informe MENSUAL sigue con el esquema de
    # siempre para que la serie quede comparable hacia atras.
    ampliada = '--clasificacion-ampliada' in sys.argv

    # ── Incluir Vacunacion ───────────────────────────────────────────────────
    # Uso:  python Temas_Consultados_Anual.py --con-vacunacion
    #
    # 'Vacunacion' esta en CATEGORIAS_EXCLUIR_DEL_RANKING porque es
    # ESTACIONAL: en meses de campaña se dispara y se mete en el top 5,
    # distorsionando la lectura del tablero mensual.
    #
    # Para informes de ventana larga esa distorsion pesa menos, y ademas es
    # una categoria real con volumen (218.006 mensajes en 2025). Este flag la
    # devuelve al ranking SOLO para esta corrida: el tablero mensual sigue
    # excluyendola.
    #
    # OJO: el maximo del ranking es la cantidad de categorias que existen.
    # Son 14 + 'Otros' = 15, menos las excluidas. Con este flag el techo pasa
    # de 13 a 14. Pedir --top por encima de eso no agrega filas.
    con_vacunacion = '--con-vacunacion' in sys.argv
    if con_vacunacion and 'Vacunación' in CATEGORIAS_EXCLUIR_DEL_RANKING:
        CATEGORIAS_EXCLUIR_DEL_RANKING.remove('Vacunación')

    # ── Tamaño del ranking ───────────────────────────────────────────────────
    # Uso:  python Temas_Consultados_Anual.py --top 15
    #
    # Por defecto usa TOP_N_RANKING (10), que es lo que va al tablero. A veces
    # piden un top mas largo para un informe puntual.
    top_n = TOP_N_RANKING
    if '--top' in sys.argv:
        try:
            top_n = int(sys.argv[sys.argv.index('--top') + 1])
            if top_n < 1:
                raise ValueError
        except (IndexError, ValueError):
            log("[ERROR] --top necesita un numero entero mayor a 0")
            log("        Ejemplo: python Temas_Consultados_Anual.py --top 15")
            return

    log("=" * 60)
    log("TEMAS CONSULTADOS - RANKING ANUAL (YTD)")
    if sin_ayuda:
        log("           >>> VARIANTE: SIN LA PALABRA 'AYUDA' <<<")
    log("=" * 60)

    if ampliada:
        res = aplicar_clasificacion_ampliada()
        log("[AMPLIADA] Revision nov-2026 activada:")
        for cat, n in res.items():
            log("           {} (+{} palabras clave)".format(cat, n))
        log("[AMPLIADA] NO comparable con los informes mensuales, que usan")
        log("           el esquema estandar.")
        log("")

    if sin_ayuda:
        sacadas = aplicar_variante_sin_ambiguas()
        for cat, palabras in sacadas.items():
            log("[VARIANTE] De '{}' se saco: {}".format(cat, ', '.join(palabras)))
        log("[VARIANTE] Los resultados NO son comparables con las corridas")
        log("           estandar ya entregadas (ene-sep 2026).")
        log("")

    # 1) Rango: desde --desde (o 1 de enero) -> hasta --hasta (o hoy)
    hoy = fecha_corte if fecha_corte else date.today()
    anio = hoy.year
    if fecha_desde:
        fecha_inicio = fecha_desde.strftime("%Y-%m-%d")
    else:
        fecha_inicio = "{:04d}-01-01".format(anio)
    fecha_fin = hoy.strftime("%Y-%m-%d")

    if fecha_desde and fecha_desde > hoy:
        log("[ERROR] --desde ({}) es posterior a la fecha de corte ({})".format(
            fecha_inicio, fecha_fin))
        return

    log("Periodo: {} a {}".format(fecha_inicio, fecha_fin))
    if top_n != TOP_N_RANKING:
        log("Ranking: TOP {} (por --top; el del tablero es {})".format(
            top_n, TOP_N_RANKING))
    if con_vacunacion:
        log("Incluye: 'Vacunación' (normalmente excluida por estacional)")

    # Avisar si el top pedido supera la cantidad de categorias disponibles
    disponibles = len(ORDEN_PRIORIDAD) + 1 - len(CATEGORIAS_EXCLUIR_DEL_RANKING)
    if top_n > disponibles:
        log("")
        log("[AVISO] Pediste TOP {} pero solo hay {} categorias disponibles.".format(
            top_n, disponibles))
        log("        El clasificador tiene {} categorias + 'Otros', y se excluyen"
            .format(len(ORDEN_PRIORIDAD)))
        log("        del ranking: {}".format(', '.join(CATEGORIAS_EXCLUIR_DEL_RANKING)))
        log("        El ranking va a salir con {} filas.".format(disponibles))
    if fecha_corte:
        log("         (fecha de corte fijada con --hasta; corrida reproducible)")
    else:
        log("         (sin --hasta: usa la fecha de HOY, la corrida NO es")
        log("          reproducible — manana daria otros numeros)")

    # 2) Credenciales AWS
    log("")
    log("Verificando credenciales AWS...")
    if not check_aws_credentials():
        return

    # 3) Query
    query = build_query(fecha_inicio, fecha_fin)
    log("")
    log("Query a ejecutar:")
    log(query)

    # 4) Ejecutar
    log("")
    log("ATENCION: la query escanea boti_message_metrics_2 por VARIOS MESES")
    log("          ({} meses aprox). Puede tardar bastante mas que la mensual.".format(hoy.month))
    with step("Query Athena (boti_message_metrics_2)"):
        df = ejecutar_query(query)
    log("[OK] {:,} filas descargadas".format(len(df)))

    if len(df) == 0:
        log("[ADVERTENCIA] La query no devolvio filas. Abortando.")
        return

    # 5) Procesar (limpieza + clasificacion)
    log("")
    with step("Procesando mensajes (filtros + limpieza + categorizacion)"):
        df = procesar_df(df)

    # 6) Setup nombres de archivo
    #
    # - Sin --desde  -> 'anual_2026'            (el YTD de siempre)
    # - Con --desde  -> '2026-07-01_a_2026-11-30'  (ventana explicita)
    #
    # Asi una corrida puntual no pisa el YTD, y el nombre dice que periodo
    # cubre sin tener que abrir el archivo.
    if fecha_desde:
        sufijo = "{}_a_{}".format(fecha_inicio, fecha_fin)
    else:
        sufijo = "anual_{}".format(anio)
    if top_n != TOP_N_RANKING:
        sufijo += "_top{}".format(top_n)
    if ampliada:
        sufijo += "_ampliada"
    if con_vacunacion:
        sufijo += "_con_vacunacion"
    if sin_ayuda:
        sufijo += "_sin_ayuda"
    out_dir = CONFIG['output_folder']
    os.makedirs(out_dir, exist_ok=True)

    path_csv = os.path.join(out_dir, "temas_consultados_{}.csv".format(sufijo))
    path_conteo = os.path.join(out_dir, "conteo_categorias_{}.xlsx".format(sufijo))
    path_ranking_txt = os.path.join(out_dir, "ranking_temas_consultados_{}.txt".format(sufijo))
    path_ranking_xlsx = os.path.join(out_dir, "ranking_temas_consultados_{}.xlsx".format(sufijo))

    # 7) CSV crudo procesado
    log("")
    with step("Guardando CSV crudo procesado"):
        df_out = df.drop(columns=['mes'])
        df_out.to_csv(path_csv, index=False, encoding='utf-8-sig', sep=';')
    log("    [OK] {}".format(path_csv))

    # 8) Conteo por categoria (todo el periodo)
    with step("Conteo por categoria (YTD)"):
        conteo = df.groupby('categoria').size().reset_index(name='Q')
        conteo = conteo.sort_values('Q', ascending=False).reset_index(drop=True)
        total = int(conteo['Q'].sum())
        conteo['%'] = (conteo['Q'] / total * 100).round(2)

        # Formato lindo para el Excel (Q en miles, % con signo)
        conteo_fmt = conteo.copy()
        conteo_fmt.columns = ['Categoria', 'Q Mensajes', '% del total']
        conteo_fmt['Q Mensajes'] = conteo_fmt['Q Mensajes'].apply(lambda x: "{:,}".format(int(x)))
        conteo_fmt['% del total'] = conteo_fmt['% del total'].apply(lambda x: "{:.2f}%".format(x))
        with pd.ExcelWriter(path_conteo) as writer:
            conteo_fmt.to_excel(writer, sheet_name='Conteo_YTD', index=False)
    log("    [OK] {} (total: {:,} mensajes clasificados)".format(path_conteo, total))

    # Log del conteo en consola
    log("    Conteo por categoria:")
    for _, row in conteo.iterrows():
        log("        {:40s} | {:>10,} | {:>6.2f}%".format(
            row['categoria'], int(row['Q']), row['%']
        ))

    # 9) Ranking (excluye 'Otros' y 'Vacunacion' - igual que el mensual)
    with step("Ranking top {} + Excel para el TABLERO".format(top_n)):
        # Conteo exacto por categoria, para que el ranking salga con numeros
        # igual que el mensual. Se arma ANTES del rename, que pisa 'categoria'.
        conteo_exacto = {
            str(cat): int(q)
            for cat, q in zip(conteo['categoria'], conteo['Q'])
        }
        # construir_ranking_texto espera columna llamada 'Tema Último Mes'
        resultado = conteo.rename(columns={'categoria': 'Tema Último Mes'})
        ranking_texto = construir_ranking_texto(resultado, conteo_exacto, top_n)
        with open(path_ranking_txt, 'w', encoding='utf-8') as f:
            f.write(ranking_texto)
        # El label lleva la fecha de corte para que el Excel se auto-documente:
        # los archivos se sobreescriben con cada corrida, asi que sin esto no
        # hay forma de saber hasta que dia llega el dato.
        if fecha_desde:
            periodo_short = "{} al {}".format(
                fecha_desde.strftime("%d/%m/%y"), hoy.strftime("%d/%m/%y")
            )
        else:
            periodo_short = "YTD-{} (al {})".format(
                str(anio)[-2:], hoy.strftime("%d/%m")
            )
        generar_excel_ranking(path_ranking_xlsx, ranking_texto, periodo_short)
    log("    [OK] {}".format(path_ranking_txt))
    log("    [OK] {}".format(path_ranking_xlsx))

    # 10) Resumen final
    log("")
    log("=" * 60)
    log("RANKING TOP {} - {} a {}".format(top_n, fecha_inicio, fecha_fin))
    log("=" * 60)
    for linea in ranking_texto.split('\n'):
        log("    " + linea)
    log("=" * 60)
    log("")
    log("Texto guardado en: {}".format(path_ranking_txt))
    log("Excel guardado en: {}".format(path_ranking_xlsx))
    log("Pegalo / copialo en la celda 'Temas mas consultados' del tablero.")

    log("")
    log("=" * 60)
    log("ARCHIVOS GENERADOS en {}/".format(out_dir))
    log("=" * 60)
    for p in [path_csv, path_conteo, path_ranking_txt, path_ranking_xlsx]:
        log("    [OK] {}".format(os.path.basename(p)))

    log("")
    log("=" * 60)
    log("PROCESO COMPLETADO EXITOSAMENTE")
    log("=" * 60)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except AttributeError:
        pass

    print("")
    print("=" * 60)
    print("  IMPORTANTE: LOGIN AWS REQUERIDO")
    print("=" * 60)
    print("  Antes de continuar, asegurate de estar logueado en AWS.")
    print("  Si tu token expiró, ejecutá en otra terminal:")
    print("")
    print("      aws-azure-login --profile default --mode=gui")
    print("")
    print("  Rol requerido: PIBADataScientist")
    print("")
    print("  NOTA: Este script escanea TODO el año en curso,")
    print("        puede tardar bastante mas que el mensual.")
    print("=" * 60)
    try:
        input("  Presioná ENTER para continuar (o Ctrl+C para cancelar)...")
    except KeyboardInterrupt:
        print("\n  Cancelado por el usuario.")
        raise SystemExit(0)
    print("")

    main()
