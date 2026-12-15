"""Normalização do conteúdo para leitura em voz alta (TTS).

Os campos dos JSONs foram escritos para serem LIDOS na tela: usam crases,
setas, "nº", abreviações e, nos tópicos técnicos, blocos de código com
quebras de linha. Um sintetizador de voz lê isso muito mal — soletra
símbolos, trava em pontuação de código e perde o fio da explicação.

Este módulo converte cada item em um texto corrido, pronto para ser falado.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Detecção de código
# ---------------------------------------------------------------------------

# Sinais de que o campo "exemplo" é código-fonte, e não uma pergunta em prosa.
_PISTAS_CODIGO = (
    "{", "}", ";", "()", "<?", "/>", "=>", "->", ":=", "==", "!=",
    "SELECT ", "CREATE ", "INSERT ", "GRANT ", "REVOKE ", "ALTER ",
    "public ", "private ", "class ", "def ", "function ", "var ", "const ",
    "import ", "FROM ", "<div", "<form", "<input", "<xs:", "<?xml",
    "pipeline", "jdbc:", "@", "#!",
)


def eh_codigo(texto: str) -> bool:
    """Heurística: o texto parece código-fonte ou comando?"""
    if not texto:
        return False
    # Várias linhas já é forte indício; uma linha só precisa de mais sinais.
    linhas = texto.count("\n")
    pistas = sum(1 for p in _PISTAS_CODIGO if p in texto)
    if linhas >= 1 and pistas >= 1:
        return True
    return pistas >= 3


# ---------------------------------------------------------------------------
# Substituições para fala
# ---------------------------------------------------------------------------

# Aplicadas em ordem. Cada par é (expressão regular, substituição).
_SUBSTITUICOES: list[tuple[re.Pattern[str], str]] = [
    # Referências normativas: "nº 400/2021" -> "número 400, de 2021"
    (re.compile(r"n[ºo°]\s*(\d[\d.]*)\s*/\s*(\d{4})", re.I), r"número \1, de \2"),
    (re.compile(r"n[ºo°]\s*(\d[\d.]*)", re.I), r"número \1"),
    # Artigos e parágrafos
    (re.compile(r"\bart\.\s*", re.I), "artigo "),
    (re.compile(r"\barts\.\s*", re.I), "artigos "),
    (re.compile(r"\binc\.\s*", re.I), "inciso "),
    (re.compile(r"§§\s*"), "parágrafos "),
    (re.compile(r"§\s*"), "parágrafo "),
    # Ordinais soltos
    (re.compile(r"(\d+)\s*[ºo°]\b"), r"\1º"),
    (re.compile(r"(\d+)\s*ª\b"), r"\1ª"),
    # Símbolos
    (re.compile(r"\s*→\s*"), " leva a "),
    (re.compile(r"\s*↔\s*"), " corresponde a "),
    (re.compile(r"(\d)\s*%"), r"\1 por cento"),
    (re.compile(r"\bR\$\s*"), "reais "),
    (re.compile(r"\s*&\s*"), " e "),
    # "A x B" com sentido de "versus" (só entre palavras, com espaços)
    (re.compile(r"(?<=[a-zà-ú])\s+x\s+(?=[A-ZÀ-Ú])"), " versus "),
    (re.compile(r"(?<=[A-ZÀ-Ú])\s+x\s+(?=[A-ZÀ-Ú])"), " versus "),
    # Intervalos de ano: "2024-2026" -> "2024 a 2026"
    (re.compile(r"\b(\d{4})\s*-\s*(\d{4})\b"), r"\1 a \2"),
    # Faixas numéricas curtas: "20 a 30" já está ok; "1-6" vira "1 a 6"
    (re.compile(r"(?<=\d)\s*–\s*(?=\d)"), " a "),
    # Unidades técnicas
    (re.compile(r"\bGbit/s\b"), "gigabits por segundo"),
    (re.compile(r"\bMbit/s\b"), "megabits por segundo"),
    (re.compile(r"\bGB/s\b"), "gigabytes por segundo"),
    (re.compile(r"\bms\b"), "milissegundos"),
    # Travessões e aspas tipográficas viram pontuação simples
    (re.compile(r"\s*—\s*"), ", "),
    (re.compile(r"[“”„]"), ""),
    (re.compile(r"[‘’]"), "'"),
    # Crases de marcação de código inline: mantém o conteúdo, tira o sinal
    (re.compile(r"`([^`]*)`"), r"\1"),
    # Ênfase em markdown
    (re.compile(r"\*{1,2}([^*]+)\*{1,2}"), r"\1"),
    # Marcadores de flexão entre parênteses: "a(s)", "aquele(s)", "do(s)".
    # Precisam sair ANTES da regra geral de parênteses, senão viram "A, S".
    (re.compile(r"\((?:s|es|as|os|a|o|ns)\)", re.I), ""),
    # Itens numerados "(1)" viram "primeiro,", para a prosódia da enumeração
    (re.compile(r"\(\s*1\s*\)"), "primeiro,"),
    (re.compile(r"\(\s*2\s*\)"), "segundo,"),
    (re.compile(r"\(\s*3\s*\)"), "terceiro,"),
    (re.compile(r"\(\s*4\s*\)"), "quarto,"),
    # Parênteses restantes viram aposto
    (re.compile(r"\s*\(\s*"), ", "),
    (re.compile(r"\s*\)\s*"), ", "),
    # Barras entre siglas: "TCP/IP" -> "TCP IP"
    (re.compile(r"(?<=[A-Z])/(?=[A-Z])"), " "),
]

_LIMPEZA_FINAL: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\s+"), " "),
    (re.compile(r"\s+([,.;:!?])"), r"\1"),
    (re.compile(r"(,\s*){2,}"), ", "),
    (re.compile(r",\s*\."), "."),
    (re.compile(r"\.{2,}"), "."),
]


def normalizar(texto: str) -> str:
    """Converte um trecho em texto corrido, legível por um sintetizador."""
    if not texto:
        return ""
    saida = texto.replace("\n", " ")
    for padrao, troca in _SUBSTITUICOES:
        saida = padrao.sub(troca, saida)
    for padrao, troca in _LIMPEZA_FINAL:
        saida = padrao.sub(troca, saida)
    return saida.strip(" ,;")


def _pontuar(frase: str) -> str:
    """Garante que o trecho termine com pontuação, para a prosódia do TTS."""
    frase = frase.strip()
    if frase and frase[-1] not in ".!?:":
        frase += "."
    return frase


# ---------------------------------------------------------------------------
# Montagem do item falado
# ---------------------------------------------------------------------------

AVISO_CODIGO = (
    "O exemplo deste item é um trecho de código, que está disponível na tela. "
    "Vou direto à explicação dele."
)


def item_para_voz(titulo: str, conteudo: dict[str, str]) -> dict:
    """Devolve as partes do item já normalizadas, mais o texto corrido completo.

    O campo "exemplo" recebe tratamento especial: quando é código-fonte,
    não é falado — no lugar entra um aviso curto, e a explicação do exemplo,
    que é prosa e se sustenta sozinha, segue normalmente.
    """
    exemplo_bruto = conteudo.get("exemplo", "")
    exemplo_e_codigo = eh_codigo(exemplo_bruto)

    partes = {
        "titulo": normalizar(titulo),
        "o_que_e": _pontuar(normalizar(conteudo.get("o_que_e", ""))),
        "explicacao": _pontuar(normalizar(conteudo.get("explicacao", ""))),
        "exemplo": AVISO_CODIGO if exemplo_e_codigo
                   else _pontuar(normalizar(exemplo_bruto)),
        "explicacao_exemplo": _pontuar(
            normalizar(conteudo.get("explicacao_exemplo", ""))
        ),
    }

    corrido = " ".join(
        [
            _pontuar(partes["titulo"]),
            partes["o_que_e"],
            partes["explicacao"],
            "Veja um exemplo." if not exemplo_e_codigo else "",
            partes["exemplo"],
            partes["explicacao_exemplo"],
        ]
    )
    corrido = re.sub(r"\s+", " ", corrido).strip()

    return {
        "partes": partes,
        "texto": corrido,
        "exemplo_e_codigo": exemplo_e_codigo,
        "caracteres": len(corrido),
        # estimativa grosseira: ~14 caracteres por segundo em fala natural
        "duracao_estimada_s": round(len(corrido) / 14),
    }
