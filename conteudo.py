"""Carregamento e indexação dos JSONs de estudo do TRT4.

Os arquivos em trt4-json/ são tratados como SOMENTE LEITURA: esta camada
apenas os carrega na memória e constrói os índices usados pelas rotas.
O progresso de estudo vive em progresso.py, em arquivo separado.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Localização dos dados
# ---------------------------------------------------------------------------

RAIZ = Path(__file__).resolve().parent

# Onde procurar os JSONs, em ordem. "dados/" vem primeiro porque é a cópia
# que viaja dentro do repositório — é ela que existe quando a API está
# hospedada, onde a pasta de trabalho local não acompanha o deploy.
CANDIDATOS = (
    RAIZ / "dados",
    RAIZ.parent / "trt4-topicos-json" / "trt4-json",
)


def descobrir_pasta() -> Path:
    """Primeira pasta candidata que exista e contenha JSONs."""
    env = os.environ.get("TRT4_JSON_DIR")
    if env:
        return Path(env)
    for caminho in CANDIDATOS:
        if caminho.is_dir() and any(caminho.glob("*.json")):
            return caminho
    return CANDIDATOS[0]


PASTA_JSON_PADRAO = descobrir_pasta()

CAMPOS_CONTEUDO = ("o_que_e", "explicacao", "exemplo", "explicacao_exemplo")


# ---------------------------------------------------------------------------
# Utilidades de texto
# ---------------------------------------------------------------------------

def sem_acento(texto: str) -> str:
    """Remove acentos, para busca insensível a diacríticos."""
    normalizado = unicodedata.normalize("NFD", texto)
    return "".join(c for c in normalizado if unicodedata.category(c) != "Mn")


def criar_slug(texto: str) -> str:
    """Converte um título em identificador de URL."""
    base = sem_acento(texto).lower()
    base = base.replace("+", " mais ").replace("#", " sharp ")
    base = re.sub(r"[^a-z0-9]+", "-", base)
    return base.strip("-") or "item"


# ---------------------------------------------------------------------------
# Modelos internos
# ---------------------------------------------------------------------------

@dataclass
class Item:
    slug: str
    titulo: str
    conteudo: dict[str, str]
    disciplina_id: str
    disciplina_titulo: str
    disciplina_numero: str
    subtopico_id: str
    subtopico_titulo: str
    peso: int | None  # None na Redação, que não tem peso de questão objetiva
    prioridade: str
    ordem: int  # posição global, usada por /proximo

    @property
    def peso_ordenacao(self) -> int:
        """Peso usado só para ordenar.

        A Redação vem com peso nulo no JSON, por não ser questão objetiva,
        mas é prova ELIMINATÓRIA com nota mínima própria — tratá-la como
        peso 0 a jogaria para o fim da fila, o que seria enganoso. Por isso
        entra no mesmo patamar dos Conhecimentos Específicos.
        """
        return 2 if self.peso is None else self.peso

    # texto concatenado e sem acento, pré-computado para a busca
    _busca: str = field(default="", repr=False)

    def resumo(self) -> dict:
        """Representação curta, para listagens e resultados de busca."""
        return {
            "slug": self.slug,
            "titulo": self.titulo,
            "disciplina": self.disciplina_titulo,
            "disciplina_id": self.disciplina_id,
            "subtopico": self.subtopico_titulo,
            "subtopico_id": self.subtopico_id,
            "peso": self.peso,
            "prioridade": self.prioridade,
        }

    def completo(self) -> dict:
        dados = self.resumo()
        dados["conteudo"] = dict(self.conteudo)
        return dados


@dataclass
class Subtopico:
    id: str
    titulo: str
    itens: list[Item]


@dataclass
class Disciplina:
    id: str
    numero: str
    titulo: str
    area: str
    peso: int | None
    prioridade: str
    arquivo: str
    subtopicos: list[Subtopico]

    @property
    def total_itens(self) -> int:
        return sum(len(s.itens) for s in self.subtopicos)

    def resumo(self) -> dict:
        return {
            "id": self.id,
            "numero": self.numero,
            "disciplina": self.titulo,
            "area": self.area,
            "peso": self.peso,
            "prioridade": self.prioridade,
            "total_subtopicos": len(self.subtopicos),
            "total_itens": self.total_itens,
        }


class Acervo:
    """Todo o conteúdo carregado, com os índices de acesso."""

    def __init__(self, pasta: Path):
        self.pasta = pasta
        self.disciplinas: list[Disciplina] = []
        self.por_disciplina: dict[str, Disciplina] = {}
        self.por_slug: dict[str, Item] = {}
        self.itens: list[Item] = []
        self.concurso: dict = {}
        self._carregar()

    # -- carga ------------------------------------------------------------

    def _carregar(self) -> None:
        if not self.pasta.is_dir():
            raise RuntimeError(
                f"Pasta de JSONs não encontrada: {self.pasta}\n"
                "Defina a variável de ambiente TRT4_JSON_DIR com o caminho correto."
            )

        arquivos = sorted(
            p for p in self.pasta.glob("*.json") if p.name != "00-indice.json"
        )
        if not arquivos:
            raise RuntimeError(f"Nenhum JSON de disciplina em {self.pasta}")

        ordem_global = 0

        for caminho in arquivos:
            with caminho.open(encoding="utf-8") as fp:
                bruto = json.load(fp)

            if not self.concurso:
                self.concurso = {
                    "concurso": bruto.get("concurso"),
                    "cargo": bruto.get("cargo"),
                    "banca": bruto.get("banca"),
                    "data_prova": bruto.get("data_prova"),
                }

            numero = caminho.name.split("-", 1)[0]
            disciplina = Disciplina(
                id=bruto["id"],
                numero=numero,
                titulo=bruto["disciplina"],
                area=bruto.get("area", ""),
                peso=None if bruto.get("peso") is None else int(bruto["peso"]),
                prioridade=bruto.get("prioridade", ""),
                arquivo=caminho.name,
                subtopicos=[],
            )

            usados: set[str] = set()

            for sub_bruto in bruto.get("subtopicos", []):
                subtopico = Subtopico(
                    id=sub_bruto["id"], titulo=sub_bruto["titulo"], itens=[]
                )

                for item_bruto in sub_bruto.get("itens", []):
                    conteudo = item_bruto.get("conteudo") or {}
                    # só expõe itens que realmente têm as quatro chaves
                    conteudo = {
                        campo: conteudo.get(campo, "") for campo in CAMPOS_CONTEUDO
                    }

                    slug = f"{numero}-{criar_slug(item_bruto['titulo'])}"
                    if slug in usados:  # desempate em caso de títulos iguais
                        sufixo = 2
                        while f"{slug}-{sufixo}" in usados:
                            sufixo += 1
                        slug = f"{slug}-{sufixo}"
                    usados.add(slug)

                    item = Item(
                        slug=slug,
                        titulo=item_bruto["titulo"],
                        conteudo=conteudo,
                        disciplina_id=disciplina.id,
                        disciplina_titulo=disciplina.titulo,
                        disciplina_numero=numero,
                        subtopico_id=subtopico.id,
                        subtopico_titulo=subtopico.titulo,
                        peso=disciplina.peso,
                        prioridade=disciplina.prioridade,
                        ordem=ordem_global,
                    )
                    item._busca = sem_acento(
                        " ".join(
                            [item.titulo, subtopico.titulo, disciplina.titulo]
                            + [conteudo[c] for c in CAMPOS_CONTEUDO]
                        )
                    ).lower()

                    ordem_global += 1
                    subtopico.itens.append(item)
                    self.itens.append(item)
                    self.por_slug[slug] = item

                disciplina.subtopicos.append(subtopico)

            self.disciplinas.append(disciplina)
            self.por_disciplina[disciplina.id] = disciplina
            # atalho: aceita também o número ("13") como identificador
            self.por_disciplina.setdefault(numero, disciplina)

    # -- consultas --------------------------------------------------------

    def subtopico(self, disciplina_id: str, subtopico_id: str) -> Subtopico | None:
        disciplina = self.por_disciplina.get(disciplina_id)
        if not disciplina:
            return None
        for sub in disciplina.subtopicos:
            # aceita o id completo ("13-arquitetura-da-pdpj-br.2") ou só o número ("2")
            if sub.id == subtopico_id or sub.id.rsplit(".", 1)[-1] == subtopico_id:
                return sub
        return None

    def buscar(self, termo: str, limite: int = 20) -> list[tuple[Item, int]]:
        """Busca simples, ordenada por onde o termo aparece.

        Pontuação: título vale mais que definição, que vale mais que o resto.
        Devolve pares (item, pontuação).
        """
        alvo = sem_acento(termo).lower().strip()
        if not alvo:
            return []

        palavras = [p for p in alvo.split() if p]
        resultados: list[tuple[Item, int]] = []

        for item in self.itens:
            titulo = sem_acento(item.titulo).lower()
            definicao = sem_acento(item.conteudo["o_que_e"]).lower()

            pontos = 0
            if alvo == titulo:
                pontos += 100
            elif alvo in titulo:
                pontos += 50
            if alvo in definicao:
                pontos += 10

            # todas as palavras precisam aparecer em algum lugar do item
            if all(p in item._busca for p in palavras):
                pontos += 5
                pontos += sum(3 for p in palavras if p in titulo)

            if pontos:
                resultados.append((item, pontos))

        if not resultados:
            # Nada encontrado por substring. Tenta aproximação: a transcrição
            # de voz erra muito ("crazy" por "crase", "kubernets" por
            # "kubernetes"), e devolver lista vazia deixaria o chatbot sem saída.
            resultados = self._aproximar(alvo, limite)

        resultados.sort(key=lambda par: (-par[1], par[0].ordem))
        return resultados[:limite]

    def _aproximar(self, alvo: str, limite: int) -> list[tuple[Item, int]]:
        """Busca por semelhança de escrita, para tolerar erro de digitação."""
        titulos = {sem_acento(i.titulo).lower(): i for i in self.itens}

        # compara o termo inteiro contra os títulos
        parecidos = difflib.get_close_matches(alvo, titulos.keys(), n=limite, cutoff=0.6)
        achados = {titulos[t].slug: (titulos[t], 2) for t in parecidos}

        # e também palavra a palavra, contra as palavras dos títulos
        vocabulario: dict[str, list[Item]] = {}
        for titulo, item in titulos.items():
            for palavra in titulo.split():
                if len(palavra) > 3:
                    vocabulario.setdefault(palavra, []).append(item)

        for palavra in alvo.split():
            if len(palavra) <= 3:
                continue
            # Palavra curta erra em proporção maior: "crazi" por "crase" já é
            # 40% do termo. Por isso o limiar afrouxa conforme o tamanho.
            corte = 0.66 if len(palavra) <= 6 else 0.78
            for proxima in difflib.get_close_matches(
                palavra, vocabulario.keys(), n=3, cutoff=corte
            ):
                for item in vocabulario[proxima]:
                    achados.setdefault(item.slug, (item, 1))

        return list(achados.values())


# ---------------------------------------------------------------------------
# Instância única
# ---------------------------------------------------------------------------

_acervo: Acervo | None = None


def obter_acervo(pasta: Path | None = None) -> Acervo:
    global _acervo
    if _acervo is None:
        _acervo = Acervo(pasta or PASTA_JSON_PADRAO)
    return _acervo


def recarregar(pasta: Path | None = None) -> Acervo:
    global _acervo
    _acervo = None
    return obter_acervo(pasta)
