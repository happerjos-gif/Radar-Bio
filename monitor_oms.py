import json
import os
import re
import xml.etree.ElementTree as ET
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
STATE_FILE = "vistos.json"

WHO_DONS_URL = (
    "https://www.who.int/api/news/diseaseoutbreaknews"
    "?sf_provider=dynamicProvider372&sf_culture=en"
    "&$orderby=PublicationDateAndTime%20desc&$top=10"
)
ECDC_RSS_URL = "https://www.ecdc.europa.eu/en/taxonomy/term/1295/feed"
DGS_RSS_URL = "https://www.dgs.pt/feed.aspx"

PALAVRAS_CRITICAS = [
    "portugal", "europa", "europe", "espanha", "spain",
    "h5n1", "avian influenza", "gripe aviária", "gripe aviaria",
    "ebola", "ébola", "marburg", "mpox", "sars", "mers",
    "anthrax", "antraz", "plague", "peste", "pandemic", "pandemia",
    "alert", "alerta", "outbreak", "surto",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RadarBioBot/1.0)"
}


def limpar_html(texto: str) -> str:
    texto_limpo = re.sub(r"<[^>]+>", " ", texto or "")
    return re.sub(r"\s+", " ", texto_limpo).strip()


def traduzir_para_pt(texto: str) -> str:
    if not texto:
        return ""
    try:
        url = "https://translate.googleapis.com/translate_a/single"
        params = {
            "client": "gtx",
            "sl": "en",
            "tl": "pt",
            "dt": "t",
            "q": texto[:1500],
        }
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        dados = resp.json()
        return "".join(parte[0] for parte in dados[0] if parte[0])
    except Exception:
        return texto


def classificar_prioridade(texto: str) -> tuple[str, bool]:
    texto_lower = texto.lower()
    encontradas = [p for p in PALAVRAS_CRITICAS if p in texto_lower]
    if encontradas:
        return "🔴 <b>ALTA PRIORIDADE</b> | ", True
    return "", False


def enviar_telegram(mensagem: str):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": mensagem,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=15)
    resp.raise_for_status()


def carregar_vistos() -> set:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            try:
                return set(json.load(f))
            except json.JSONDecodeError:
                return set()
    return set()


def salvar_vistos(vistos: set):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(vistos), f, indent=2)


def processar_oms(vistos: set) -> int:
    enviados = 0
    try:
        resp = requests.get(WHO_DONS_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        alertas = resp.json().get("value", [])

        for item in reversed(alertas):
            alerta_id = item.get("UrlName") or item.get("Id")
            if not alerta_id or alerta_id in vistos:
                continue

            titulo_en = item.get("Title", "Sem título")
            resumo_en = limpar_html(item.get("Overview") or item.get("Summary") or "")

            tag_risco, _ = classificar_prioridade(f"{titulo_en} {resumo_en}")
            titulo_pt = traduzir_para_pt(titulo_en)
            resumo_pt = traduzir_para_pt(resumo_en[:500]) if resumo_en else ""

            data = item.get("PublicationDateAndTime", "")[:10]
            link = f"https://www.who.int/emergencies/disease-outbreak-news/item/{alerta_id}"

            msg = (
                f"{tag_risco}🌍 <b>Novo Alerta OMS (DON)</b>\n\n"
                f"<b>Título:</b> {titulo_pt}\n"
                f"<b>Data:</b> {data}\n"
            )
            if resumo_pt:
                msg += f"\n<b>Resumo:</b> {resumo_pt}\n"
            msg += f"\n🔗 <a href='{link}'>Ler boletim oficial</a>"

            enviar_telegram(msg)
            vistos.add(alerta_id)
            enviados += 1
    except Exception as e:
        print(f"[OMS] Erro ao verificar: {e}")
    return enviados


def processar_rss(url: str, prefixo: str, cabecalho: str, traduzir: bool, vistos: set) -> int:
    enviados = 0
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        itens = root.findall(".//item")[:5]

        for item in reversed(itens):
            link = (item.findtext("link") or "").strip()
            guid = (item.findtext("guid") or link).strip()
            alerta_id = f"{prefixo}:{guid}"
            if not guid or alerta_id in vistos:
                continue

            titulo_raw = limpar_html(item.findtext("title") or "Sem título")
            resumo_raw = limpar_html(item.findtext("description") or "")
            data = (item.findtext("pubDate") or "")[:16]

            tag_risco, _ = classificar_prioridade(f"{titulo_raw} {resumo_raw}")
            if traduzir:
                titulo_pt = traduzir_para_pt(titulo_raw)
                resumo_pt = traduzir_para_pt(resumo_raw[:500]) if resumo_raw else ""
            else:
                titulo_pt = titulo_raw
                resumo_pt = resumo_raw[:500]

            msg = (
                f"{tag_risco}{cabecalho}\n\n"
                f"<b>Título:</b> {titulo_pt}\n"
            )
            if data:
                msg += f"<b>Data:</b> {data}\n"
            if resumo_pt:
                msg += f"\n<b>Resumo:</b> {resumo_pt}\n"
            if link:
                msg += f"\n🔗 <a href='{link}'>Ler comunicado oficial</a>"

            enviar_telegram(msg)
            vistos.add(alerta_id)
            enviados += 1
    except Exception as e:
        print(f"[{prefixo}] Erro ao verificar: {e}")
    return enviados


def verificar_alertas():
    vistos = carregar_vistos()
    total = 0

    total += processar_oms(vistos)
    total += processar_rss(
        url=ECDC_RSS_URL,
        prefixo="ECDC",
        cabecalho="🇪🇺 <b>Novo Alerta ECDC (Europa)</b>",
        traduzir=True,
        vistos=vistos,
    )
    total += processar_rss(
        url=DGS_RSS_URL,
        prefixo="DGS",
        cabecalho="🇵🇹 <b>Novo Comunicado DGS (Portugal)</b>",
        traduzir=False,
        vistos=vistos,
    )

    if total > 0:
        salvar_vistos(vistos)
    print(f"Concluído. Total de novos alertas enviados: {total}")


if __name__ == "__main__":
    verificar_alertas()
