"""Progresso de estudo, guardado fora dos arquivos de conteúdo.

Decisão de projeto: os JSONs em trt4-json/ têm cerca de 700 KB de conteúdo
escrito e NÃO são alterados pela API. O progresso fica neste arquivo próprio,
pequeno e fácil de versionar ou apagar sem risco para o conteúdo.

Quem quiser o tracker original atualizado usa POST /sincronizar, que grava
os campos de progresso de volta nos JSONs — aí sim, com cópia de segurança.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

RAIZ = Path(__file__).resolve().parent

# Em hospedagem gratuita o disco costuma ser EFÊMERO: o arquivo some a cada
# reinício ou novo deploy. PROGRESSO_ARQUIVO permite apontar para um volume
# persistente, quando o serviço oferecer um.
ARQUIVO_PROGRESSO = Path(
    os.environ.get("PROGRESSO_ARQUIVO", RAIZ / "progresso.json")
)

_trava = Lock()

REGISTRO_VAZIO = {
    "estudado": False,
    "revisoes": [],
    "questoes_resolvidas": 0,
    "acertos": 0,
}


def _agora() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class Progresso:
    def __init__(self, caminho: Path = ARQUIVO_PROGRESSO):
        self.caminho = caminho
        self.dados: dict[str, dict] = {}
        self._ler()

    # -- persistência -----------------------------------------------------

    def _ler(self) -> None:
        if self.caminho.exists():
            with self.caminho.open(encoding="utf-8") as fp:
                self.dados = json.load(fp)

    def _gravar(self) -> None:
        # grava em arquivo temporário e troca, para não corromper em caso de falha
        temporario = self.caminho.with_suffix(".json.tmp")
        with temporario.open("w", encoding="utf-8") as fp:
            json.dump(self.dados, fp, ensure_ascii=False, indent=2)
            fp.write("\n")
        temporario.replace(self.caminho)

    # -- leitura ----------------------------------------------------------

    def de(self, slug: str) -> dict:
        return {**REGISTRO_VAZIO, **self.dados.get(slug, {})}

    def estudados(self) -> set[str]:
        return {s for s, d in self.dados.items() if d.get("estudado")}

    # -- escrita ----------------------------------------------------------

    def atualizar(
        self,
        slug: str,
        *,
        estudado: bool | None = None,
        registrar_revisao: bool = False,
        questoes_resolvidas: int | None = None,
        acertos: int | None = None,
    ) -> dict:
        with _trava:
            registro = self.de(slug)

            if estudado is not None:
                registro["estudado"] = estudado
                if estudado and not registro["revisoes"]:
                    registro["revisoes"] = [_agora()]

            if registrar_revisao:
                registro["revisoes"] = [*registro["revisoes"], _agora()]

            if questoes_resolvidas is not None:
                registro["questoes_resolvidas"] = questoes_resolvidas
            if acertos is not None:
                registro["acertos"] = acertos

            # acertos nunca excedem as questões resolvidas
            registro["acertos"] = min(
                registro["acertos"], registro["questoes_resolvidas"]
            )

            self.dados[slug] = registro
            self._gravar()
            return registro

    def zerar(self, slug: str) -> None:
        with _trava:
            self.dados.pop(slug, None)
            self._gravar()


# ---------------------------------------------------------------------------
# Sincronização de volta para os JSONs originais
# ---------------------------------------------------------------------------

def sincronizar_com_jsons(acervo, progresso: Progresso, fazer_backup: bool = True) -> dict:
    """Escreve os campos de progresso nos arquivos JSON originais.

    Mexe SOMENTE em: estudado (item) e status, revisoes, questoes_resolvidas,
    acertos (subtópico e disciplina). Nenhum campo de conteúdo é tocado.
    """
    alterados: list[str] = []
    itens_marcados = 0

    for disciplina in acervo.disciplinas:
        caminho = acervo.pasta / disciplina.arquivo
        with caminho.open(encoding="utf-8") as fp:
            bruto = json.load(fp)

        mudou = False
        total_disc = acertos_disc = questoes_disc = estudados_disc = 0

        for sub_bruto in bruto.get("subtopicos", []):
            sub = next(
                (s for s in disciplina.subtopicos if s.id == sub_bruto["id"]), None
            )
            if sub is None:
                continue

            estudados_sub = questoes_sub = acertos_sub = 0
            revisoes_sub: list[str] = []

            for item_bruto in sub_bruto.get("itens", []):
                item = next(
                    (i for i in sub.itens if i.titulo == item_bruto["titulo"]), None
                )
                if item is None:
                    continue

                registro = progresso.de(item.slug)
                if item_bruto.get("estudado") != registro["estudado"]:
                    item_bruto["estudado"] = registro["estudado"]
                    mudou = True
                    itens_marcados += 1

                estudados_sub += 1 if registro["estudado"] else 0
                questoes_sub += registro["questoes_resolvidas"]
                acertos_sub += registro["acertos"]
                revisoes_sub.extend(registro["revisoes"])

            total_sub = len(sub.itens)
            novo_status = (
                "concluido" if total_sub and estudados_sub == total_sub
                else "em_andamento" if estudados_sub
                else "nao_iniciado"
            )
            revisoes_sub = sorted(set(revisoes_sub))

            if (
                sub_bruto.get("status") != novo_status
                or sub_bruto.get("questoes_resolvidas") != questoes_sub
                or sub_bruto.get("acertos") != acertos_sub
                or sub_bruto.get("revisoes") != revisoes_sub
            ):
                sub_bruto["status"] = novo_status
                sub_bruto["questoes_resolvidas"] = questoes_sub
                sub_bruto["acertos"] = acertos_sub
                sub_bruto["revisoes"] = revisoes_sub
                mudou = True

            total_disc += total_sub
            estudados_disc += estudados_sub
            questoes_disc += questoes_sub
            acertos_disc += acertos_sub

        status_disc = (
            "concluido" if total_disc and estudados_disc == total_disc
            else "em_andamento" if estudados_disc
            else "nao_iniciado"
        )
        if bruto.get("status") != status_disc:
            bruto["status"] = status_disc
            mudou = True

        if mudou:
            if fazer_backup:
                backup = caminho.with_suffix(".json.bak")
                if not backup.exists():
                    shutil.copy2(caminho, backup)
            temporario = caminho.with_suffix(".json.tmp")
            with temporario.open("w", encoding="utf-8") as fp:
                json.dump(bruto, fp, ensure_ascii=False, indent=2)
                fp.write("\n")
            temporario.replace(caminho)
            alterados.append(disciplina.arquivo)

    return {
        "arquivos_alterados": alterados,
        "total_arquivos_alterados": len(alterados),
        "itens_com_flag_atualizada": itens_marcados,
        "backup": "criado como .json.bak (apenas na primeira sincronização)"
        if fazer_backup else "não solicitado",
    }


_progresso: Progresso | None = None


def obter_progresso() -> Progresso:
    global _progresso
    if _progresso is None:
        _progresso = Progresso()
    return _progresso
