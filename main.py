"""API de estudos para o concurso TRT4 - cargo 14 (Analista Judiciário / TI).

Serve o conteúdo dos 21 JSONs de estudo por rota HTTP, com um formato
alternativo pronto para leitura em voz alta por um chatbot com TTS.

Subir:  uvicorn main:app --reload
Docs:   http://127.0.0.1:8000/docs
"""

from __future__ import annotations

import ipaddress
import os
import random
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import conteudo as mod_conteudo
import voz as mod_voz
from progresso import obter_progresso, sincronizar_com_jsons

# ---------------------------------------------------------------------------
# Inicialização
# ---------------------------------------------------------------------------

pasta_env = os.environ.get("TRT4_JSON_DIR")
acervo = mod_conteudo.obter_acervo(Path(pasta_env) if pasta_env else None)
progresso = obter_progresso()

app = FastAPI(
    title="API de Estudos TRT4 - Cargo 14 (TI)",
    description=(
        "Conteúdo de estudo do Edital TRT4 nº 01/2026, opção 14 "
        "(Analista Judiciário - Apoio Especializado - Tecnologia da Informação).\n\n"
        "Cada item traz **o que é**, **explicação**, **exemplo prático** e "
        "**explicação do exemplo**. Acrescente `?formato=voz` às rotas de "
        "conteúdo para receber o texto normalizado para síntese de fala."
    ),
    version="1.0.0",
)

# Liberado para o chatbot poder consumir de qualquer origem local.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "PATCH", "POST"],
    allow_headers=["*"],
)

Formato = Literal["texto", "voz", "ambos"]


# ---------------------------------------------------------------------------
# Escrita: apenas local
# ---------------------------------------------------------------------------

# Esta API é SOMENTE LEITURA pela rede, por decisão de projeto.
#
# O conteúdo de estudo é público e não tem o que proteger, então as rotas de
# leitura ficam abertas — é o que o chatbot de voz consome, sem precisar de
# chave nem cabeçalho nenhum. Já as rotas que escrevem só respondem a quem
# chama da própria máquina.
#
# O motivo de não haver uma chave que libere a escrita remota: ela teria de
# viver na configuração do chatbot, seria um segredo a mais para vazar, e
# serviria para gravar num disco efêmero, que some a cada novo deploy. O
# progresso de verdade é o da máquina do usuário, onde o arquivo persiste e
# POST /sincronizar atualiza o tracker.


def _e_local(host: str | None) -> bool:
    if not host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def exigir_escrita(request: Request) -> None:
    """Deixa passar apenas quem chama da própria máquina."""
    # Um cabeçalho de encaminhamento significa que a requisição passou por um
    # proxy — ou seja, veio da rede. O uvicorn reescreve o IP do cliente a
    # partir desse cabeçalho, então, sem esta checagem, bastaria forjar
    # "X-Forwarded-For: 127.0.0.1" para se passar por local.
    veio_de_proxy = any(
        h in request.headers for h in ("x-forwarded-for", "forwarded", "x-real-ip")
    )
    if not veio_de_proxy and _e_local(
        request.client.host if request.client else None
    ):
        return

    raise HTTPException(
        status_code=403,
        detail=(
            "Esta API é somente leitura pela rede. As rotas de conteúdo estão "
            "abertas e não exigem autenticação. Para marcar progresso, rode a "
            "API na sua própria máquina."
        ),
    )


# ---------------------------------------------------------------------------
# Modelos de entrada
# ---------------------------------------------------------------------------

class AtualizacaoItem(BaseModel):
    estudado: bool | None = Field(None, description="Marca ou desmarca como estudado.")
    registrar_revisao: bool = Field(
        False, description="Acrescenta o momento atual à lista de revisões."
    )
    questoes_resolvidas: int | None = Field(None, ge=0)
    acertos: int | None = Field(None, ge=0)


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------

def _montar_item(item: mod_conteudo.Item, formato: Formato) -> dict:
    dados = item.completo()
    dados["progresso"] = progresso.de(item.slug)

    if formato in ("voz", "ambos"):
        dados["voz"] = mod_voz.item_para_voz(item.titulo, item.conteudo)
    if formato == "voz":
        dados.pop("conteudo", None)

    return dados


def _item_ou_404(slug: str) -> mod_conteudo.Item:
    item = acervo.por_slug.get(slug)
    if item is None:
        sugestoes = [
            i.slug for i, _ in acervo.buscar(slug.replace("-", " "), limite=5)
        ]
        raise HTTPException(
            status_code=404,
            detail={
                "erro": f"Item '{slug}' não encontrado.",
                "sugestoes": sugestoes,
            },
        )
    return item


# ---------------------------------------------------------------------------
# Rotas: panorama
# ---------------------------------------------------------------------------

@app.get("/", tags=["panorama"], summary="Informações gerais da API")
def raiz() -> dict:
    estudados = progresso.estudados()
    return {
        **acervo.concurso,
        "total_disciplinas": len(acervo.disciplinas),
        "total_itens": len(acervo.itens),
        "itens_estudados": len(estudados),
        "pasta_json": str(acervo.pasta),
        "documentacao": "/docs",
        "escrita": "somente da máquina local",
        "leitura": "aberta, sem autenticação",
        "rotas": [
            "GET  /topicos",
            "GET  /topicos/{disciplina}",
            "GET  /topicos/{disciplina}/{subtopico}",
            "GET  /itens/{slug}?formato=voz",
            "GET  /buscar?q=crase",
            "GET  /proximo",
            "GET  /aleatorio",
            "GET  /estatisticas",
            "PATCH /itens/{slug}",
            "POST /sincronizar",
        ],
    }


@app.get("/topicos", tags=["panorama"], summary="Lista as disciplinas")
def listar_topicos() -> dict:
    estudados = progresso.estudados()
    saida = []
    for disciplina in acervo.disciplinas:
        resumo = disciplina.resumo()
        feitos = sum(
            1
            for sub in disciplina.subtopicos
            for item in sub.itens
            if item.slug in estudados
        )
        resumo["itens_estudados"] = feitos
        resumo["percentual"] = (
            round(100 * feitos / resumo["total_itens"], 1)
            if resumo["total_itens"]
            else 0.0
        )
        saida.append(resumo)
    return {"total": len(saida), "disciplinas": saida}


@app.get(
    "/topicos/{disciplina}",
    tags=["conteúdo"],
    summary="Uma disciplina inteira",
)
def obter_disciplina(
    disciplina: str,
    formato: Formato = "texto",
    so_titulos: bool = Query(
        False, description="Devolve só a árvore de títulos, sem o conteúdo."
    ),
) -> dict:
    alvo = acervo.por_disciplina.get(disciplina)
    if alvo is None:
        raise HTTPException(
            status_code=404,
            detail={
                "erro": f"Disciplina '{disciplina}' não encontrada.",
                "disponiveis": [d.id for d in acervo.disciplinas],
            },
        )

    subtopicos = []
    for sub in alvo.subtopicos:
        if so_titulos:
            itens = [{"slug": i.slug, "titulo": i.titulo} for i in sub.itens]
        else:
            itens = [_montar_item(i, formato) for i in sub.itens]
        subtopicos.append(
            {
                "id": sub.id,
                "titulo": sub.titulo,
                "total_itens": len(sub.itens),
                "itens": itens,
            }
        )

    return {**alvo.resumo(), "subtopicos": subtopicos}


@app.get(
    "/topicos/{disciplina}/{subtopico}",
    tags=["conteúdo"],
    summary="Um subtópico",
)
def obter_subtopico(
    disciplina: str, subtopico: str, formato: Formato = "texto"
) -> dict:
    sub = acervo.subtopico(disciplina, subtopico)
    if sub is None:
        raise HTTPException(
            status_code=404,
            detail=f"Subtópico '{subtopico}' não encontrado em '{disciplina}'.",
        )
    return {
        "id": sub.id,
        "titulo": sub.titulo,
        "total_itens": len(sub.itens),
        "itens": [_montar_item(i, formato) for i in sub.itens],
    }


# ---------------------------------------------------------------------------
# Rotas: item individual — o caminho que o chatbot mais usa
# ---------------------------------------------------------------------------

@app.get("/itens/{slug}", tags=["conteúdo"], summary="Um item pelo slug")
def obter_item(slug: str, formato: Formato = "texto") -> dict:
    return _montar_item(_item_ou_404(slug), formato)


@app.get("/buscar", tags=["conteúdo"], summary="Busca por termo")
def buscar(
    q: str = Query(..., min_length=2, description="Termo de busca, ex.: crase, JWT"),
    limite: int = Query(20, ge=1, le=100),
    formato: Formato = "texto",
    completo: bool = Query(
        False, description="Inclui o conteúdo de cada resultado, não só o resumo."
    ),
) -> dict:
    achados = acervo.buscar(q, limite=limite)
    resultados = []
    for item, pontos in achados:
        bloco = _montar_item(item, formato) if completo else item.resumo()
        bloco["relevancia"] = pontos
        resultados.append(bloco)
    return {"termo": q, "total": len(resultados), "resultados": resultados}


@app.get(
    "/proximo",
    tags=["estudo"],
    summary="Próximo item a estudar, por prioridade",
)
def proximo(formato: Formato = "texto", disciplina: str | None = None) -> dict:
    """Escolhe o próximo item não estudado.

    Ordem: peso da disciplina (específicos valem 2), depois prioridade
    declarada no JSON, depois a ordem do edital.
    """
    estudados = progresso.estudados()
    candidatos = [i for i in acervo.itens if i.slug not in estudados]

    if disciplina:
        candidatos = [
            i
            for i in candidatos
            if disciplina in (i.disciplina_id, i.disciplina_numero)
        ]

    if not candidatos:
        return {
            "mensagem": "Nada pendente com esse filtro. Tudo estudado.",
            "item": None,
        }

    ranque = {"alta": 0, "media": 1, "média": 1, "baixa": 2}
    candidatos.sort(
        key=lambda i: (-i.peso_ordenacao, ranque.get(i.prioridade.lower(), 3), i.ordem)
    )
    escolhido = candidatos[0]

    return {
        "restantes": len(candidatos),
        "criterio": "maior peso, depois prioridade, depois ordem do edital",
        "item": _montar_item(escolhido, formato),
    }


@app.get("/aleatorio", tags=["estudo"], summary="Um item ao acaso, para revisão")
def aleatorio(
    formato: Formato = "texto",
    disciplina: str | None = None,
    so_estudados: bool = Query(
        False, description="Sorteia apenas entre os já marcados como estudados."
    ),
) -> dict:
    universo = acervo.itens
    if disciplina:
        universo = [
            i for i in universo
            if disciplina in (i.disciplina_id, i.disciplina_numero)
        ]
    if so_estudados:
        estudados = progresso.estudados()
        universo = [i for i in universo if i.slug in estudados]

    if not universo:
        raise HTTPException(status_code=404, detail="Nenhum item com esse filtro.")

    return {"item": _montar_item(random.choice(universo), formato)}


# ---------------------------------------------------------------------------
# Rotas: progresso
# ---------------------------------------------------------------------------

@app.patch("/itens/{slug}", tags=["estudo"], summary="Atualiza o progresso de um item")
def atualizar_item(
    slug: str, dados: AtualizacaoItem, _=Depends(exigir_escrita)
) -> dict:
    item = _item_ou_404(slug)
    registro = progresso.atualizar(
        slug,
        estudado=dados.estudado,
        registrar_revisao=dados.registrar_revisao,
        questoes_resolvidas=dados.questoes_resolvidas,
        acertos=dados.acertos,
    )
    return {"slug": item.slug, "titulo": item.titulo, "progresso": registro}


@app.get("/estatisticas", tags=["estudo"], summary="Panorama do progresso")
def estatisticas() -> dict:
    estudados = progresso.estudados()
    total = len(acervo.itens)

    questoes = acertos = 0
    for registro in progresso.dados.values():
        questoes += registro.get("questoes_resolvidas", 0)
        acertos += registro.get("acertos", 0)

    por_disciplina = []
    for disciplina in acervo.disciplinas:
        itens = [i for sub in disciplina.subtopicos for i in sub.itens]
        feitos = sum(1 for i in itens if i.slug in estudados)
        por_disciplina.append(
            {
                "id": disciplina.id,
                "disciplina": disciplina.titulo,
                "peso": disciplina.peso,
                "prioridade": disciplina.prioridade,
                "estudados": feitos,
                "total": len(itens),
                "percentual": round(100 * feitos / len(itens), 1) if itens else 0.0,
            }
        )

    return {
        "data_prova": acervo.concurso.get("data_prova"),
        "itens_estudados": len(estudados),
        "total_itens": total,
        "percentual_geral": round(100 * len(estudados) / total, 1) if total else 0.0,
        "questoes_resolvidas": questoes,
        "acertos": acertos,
        "aproveitamento": round(100 * acertos / questoes, 1) if questoes else None,
        "por_disciplina": por_disciplina,
    }


@app.post(
    "/sincronizar",
    tags=["estudo"],
    summary="Grava o progresso de volta nos JSONs do tracker",
)
def sincronizar(backup: bool = True, _=Depends(exigir_escrita)) -> dict:
    """Escreve estudado/status/revisoes/questoes/acertos nos arquivos originais.

    Nenhum campo de conteúdo é alterado. Na primeira execução é criada uma
    cópia .json.bak de cada arquivo modificado.
    """
    return sincronizar_com_jsons(acervo, progresso, fazer_backup=backup)


@app.post("/recarregar", tags=["panorama"], summary="Relê os JSONs do disco")
def recarregar(_=Depends(exigir_escrita)) -> dict:
    global acervo
    acervo = mod_conteudo.recarregar(acervo.pasta)
    return {"total_itens": len(acervo.itens), "pasta": str(acervo.pasta)}
