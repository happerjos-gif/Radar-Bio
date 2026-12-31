import json
import os
import re
import requests

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
STATE_FILE = "vistos.json"

WHO_DONS_URL = (
    "https://www.who.int/api/news/diseaseoutbreaknews"
    "?sf_provider=dynamicProvider372&sf_culture=en"
    "&$orderby=PublicationDateAndTime%20desc&$top=10"
)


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
            "q": texto[:1500],  # evita exceder o limite da tradução
        }
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        dados = resp.json()
        return "".join(parte[0] for parte in dados[0] if parte[0])
    except Exception:
        return texto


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


def verificar_alertas():
    vistos = carregar_vistos()
    novos_enviados = 0

    resp = requests.get(WHO_DONS_URL, timeout=20)
    resp.raise_for_status()
    alertas = resp.json().get("value", [])

    for item in reversed(alertas):
        alerta_id = item.get("UrlName") or item.get("Id")
        if not alerta_id or alerta_id in vistos:
            continue

        titulo_en = item.get("Title", "Sem título")
        titulo_pt = traduzir_para_pt(titulo_en)

        resumo_bruto = item.get("Overview") or item.get("Summary") or ""
        resumo_en = limpar_html(resumo_bruto)
        resumo_pt = traduzir_para_pt(resumo_en[:500]) if resumo_en else ""

        data = item.get("PublicationDateAndTime", "")[:10]
        link = f"https://www.who.int/emergencies/disease-outbreak-news/item/{alerta_id}"

        msg = (
            f"🚨 <b>Novo Alerta OMS (DON)</b>\n\n"
            f"<b>Título:</b> {titulo_pt}\n"
            f"<b>Data:</b> {data}\n"
        )
        if resumo_pt:
            msg += f"\n<b>Resumo:</b> {resumo_pt}\n"
        msg += f"\n🔗 <a href='{link}'>Ler boletim oficial</a>"

        enviar_telegram(msg)
        vistos.add(alerta_id)
        novos_enviados += 1

    if novos_enviados > 0:
        salvar_vistos(vistos)
    print(f"Concluído. Novos alertas enviados: {novos_enviados}")


if __name__ == "__main__":
    verificar_alertas()
