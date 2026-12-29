import sys
sys.path.insert(0, ".")
import datetime
from src.collector.manual_curation import ManualCurationCollector
from src.collector.gemini_search import GeminiDataCollector
from src.models import NewsletterReport, ExecutiveBullet
from src.newsletter.renderer import NewsletterRenderer
from src.processor.claude_synthesizer import format_date_es, score_importance, summarize_content
from src.collector.recency_filter import filter_items_in_current_month

# Permite fijar el mes de corte explicitamente (ej. "2026-11-30" para cerrar la
# edicion de noviembre aunque ya haya iniciado diciembre) en vez de usar la
# fecha real de hoy, que de otro modo saltaria el filtro al mes en curso.
reference_date = datetime.date.today()
if len(sys.argv) > 1:
    reference_date = datetime.date.fromisoformat(sys.argv[1])

# Excepciones editoriales explicitas: notas que, aunque su published_date real
# caiga fuera del mes de corte, el usuario pidio incluir igual por su relevancia.
# La fecha mostrada en la tarjeta sigue siendo la real (no se falsea), solo se
# salta el filtro de mes para esa URL puntual. Estas excepciones son propias de
# la edicion de NOVIEMBRE (es cuando se pidieron) y no deben aplicarse a otras
# ediciones (ej. diciembre), donde esas mismas notas ya caen en su mes real.
FORCE_INCLUDE_URLS = set()
if reference_date.year == 2026 and reference_date.month == 11:
    FORCE_INCLUDE_URLS = {
        "https://www.linkedin.com/posts/ahmx_asociaciaejnhealthtechmaezxico-ahmx-naaleens-activity-7533566389937266688-RZ4o",
        "https://www.eluniversal.com.mx/nacion/diputados-avalan-en-comision-reforma-para-regular-seguros-de-gastos-medicos-mayores-pasa-al-pleno/",
        "https://www.defensamedicolegal.com.mx/post/salud-digna-abrir%C3%A1-14-nuevas-cl%C3%ADnicas-en-m%C3%A9xico-qu%C3%A9-se-sabe-del-proyecto",
        "https://lnkd.in/p/gGz-Qdcz",
    }

manual = ManualCurationCollector().fetch_curated_posts()
gemini = GeminiDataCollector()  # sin API key -> mock, solo para nota_principal de referencia si falta

# Solo notas del mes calendario en curso: lo que ya salio en la edicion del mes
# pasado no debe repetirse, aunque siga dentro de una ventana movil de dias.
manual = {
    cat: filter_items_in_current_month(
        [item for item in items if item.url not in FORCE_INCLUDE_URLS],
        reference_date=reference_date,
    ) + [item for item in items if item.url in FORCE_INCLUDE_URLS]
    for cat, items in manual.items()
}

# Resumen de una sola idea principal por nota: la tarjeta debe leerse como
# resumen ejecutivo (idea clave + palabras clave), no como el cuerpo completo.
for items in manual.values():
    for item in items:
        item.content = summarize_content(item.content, max_sentences=1, max_chars=180)

# Nota principal: la de mayor score entre todas las categorias (o la unica marcada como tal),
# mas las notas que el usuario pidio destacar explicitamente como principales tambien
# (se sacan de su categoria de origen para no duplicarlas). Al igual que arriba,
# este pin fue pedido especificamente para la edicion de noviembre.
PIN_AS_NOTA_PRINCIPAL_URLS = []
if reference_date.year == 2026 and reference_date.month == 11:
    PIN_AS_NOTA_PRINCIPAL_URLS = [
        "https://www.mobihealthnews.com/news/apple-launches-research-study-openevidence",
        "https://www.linkedin.com/posts/ahmx_asociaciaejnhealthtechmaezxico-ahmx-naaleens-activity-7533566389937266688-RZ4o",
    ]
elif reference_date.year == 2026 and reference_date.month == 12:
    PIN_AS_NOTA_PRINCIPAL_URLS = [
        "https://lnkd.in/p/gGz-Qdcz",
        "https://www.trece.health/",
    ]

nota_principal = []
if manual.get("nota_principal"):
    nota_principal.append(sorted(manual["nota_principal"], key=score_importance, reverse=True)[0])

for pin_url in PIN_AS_NOTA_PRINCIPAL_URLS:
    for cat, items in manual.items():
        match = next((item for item in items if item.url == pin_url), None)
        if match:
            manual[cat] = [item for item in items if item.url != pin_url]
            nota_principal.append(match)
            break

# Respaldo: si ninguna nota quedo marcada explicitamente como "nota_principal"
# en los datos, se promueve la de mayor relevancia estrategica entre todas las
# categorias (se saca de su categoria de origen para no duplicarla).
if not nota_principal:
    all_items = [(cat, item) for cat, items in manual.items() for item in items]
    if all_items:
        best_cat, best_item = max(all_items, key=lambda ci: score_importance(ci[1]))
        manual[best_cat] = [item for item in manual[best_cat] if item.url != best_item.url]
        nota_principal.append(best_item)

def sort_desc(items):
    return sorted(items, key=lambda i: i.published_date or "", reverse=True)

competencia = sort_desc(manual.get("competencia", []))
sector_publico = sort_desc(manual.get("sector_publico_salud", []))
ia_salud_laboratorios = sort_desc(manual.get("ia_salud_laboratorios", []))
canales_informacion = sort_desc(manual.get("canales_informacion", []))
sector_privado = sort_desc(manual.get("sector_privado_salud", []))

def bullet(label, item):
    return ExecutiveBullet(text=f"**{label}**: {item.title}.", url=item.url, source_domain=item.source_domain)

bullets = []
nota_principal_labels = ["Consolidación global del sector", "Innovación en IA y salud digital", "Nuevo actor en salud digital"]
for i, nota in enumerate(nota_principal):
    label = nota_principal_labels[i] if i < len(nota_principal_labels) else "Nota destacada"
    bullets.append(bullet(label, nota))

# Notas que el usuario pidio explicitamente destacar en el resumen ejecutivo,
# ademas de las automaticas (no se sacan de su categoria de origen).
FORCE_BULLET_URLS = [
    ("https://lnkd.in/p/gCPrt4wX", "Movimiento directo de competencia"),
    ("https://www.instagram.com/share/EOYDv5vjC", "Expansión de competencia local"),
    ("https://www.eluniversal.com.mx/nacion/diputados-avalan-en-comision-reforma-para-regular-seguros-de-gastos-medicos-mayores-pasa-al-pleno/", "Agenda regulatoria"),
]
all_items_flat = [item for items in manual.values() for item in items]
used_urls = {n.url for n in nota_principal}
for url, label in FORCE_BULLET_URLS:
    match = next((item for item in all_items_flat if item.url == url), None)
    if match and match.url not in used_urls:
        bullets.append(bullet(label, match))
        used_urls.add(match.url)

if ia_salud_laboratorios:
    bullets.append(bullet("IA en salud/laboratorios", ia_salud_laboratorios[0]))
if sector_privado:
    bullets.append(bullet("Dinámica de sector privado", sector_privado[0]))

report = NewsletterReport(
    title="Newsletter de Inteligencia de Mercado y Salud",
    edition_date=format_date_es(reference_date),
    frequency="Mensual",
    target_audience="DG",
    nota_principal=nota_principal,
    competencia=competencia,
    sector_publico=sector_publico,
    ia_salud_laboratorios=ia_salud_laboratorios,
    canales_informacion=canales_informacion,
    sector_privado=sector_privado,
    resumen_ejecutivo=bullets,
    editor_name="Dirección de Proyectos Estratégicos",
    editor_role="Certus Laboratorio",
    is_verified_by_guardrails=True
)

renderer = NewsletterRenderer()
out = renderer.save_html_preview(report, "output/reporte_ampliado.html")
print("OK ->", out)
print(f"nota_principal: {len(nota_principal)}")
print(f"competencia: {len(competencia)}")
print(f"sector_publico: {len(sector_publico)}")
print(f"ia_salud_laboratorios: {len(ia_salud_laboratorios)}")
print(f"canales_informacion: {len(canales_informacion)}")
print(f"sector_privado: {len(sector_privado)}")
