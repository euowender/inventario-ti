"""Escrita do relatório de inventário em JSON e CSV."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from pathlib import Path
from typing import Any


def _escrever_atomico(destino: Path, escrever) -> Path:
    """Escreve via arquivo temporário + rename (nunca deixa relatório parcial)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, temporario = tempfile.mkstemp(
        dir=str(destino.parent), prefix=destino.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as arquivo:
            escrever(arquivo)
        os.replace(temporario, destino)
    except BaseException:
        try:
            os.unlink(temporario)
        except OSError:
            pass
        raise
    return destino


def _escapar_formula_csv(valor: str) -> str:
    """Neutraliza injeção de fórmula em planilhas (células iniciadas por =,+,-,@)."""
    if valor and valor[0] in "=+-@\t\r":
        return "'" + valor
    return valor


def escrever_json(relatorio: dict, caminho: str | Path) -> Path:
    """Escreve o relatório em JSON (UTF-8, indentado) e retorna o caminho."""
    destino = Path(caminho)

    def _escrever(arquivo) -> None:
        json.dump(relatorio, arquivo, indent=2, ensure_ascii=False)
        arquivo.write("\n")

    return _escrever_atomico(destino, _escrever)


def _formatar_valor(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, (list, tuple)):
        return "; ".join(_formatar_valor(v) for v in valor)
    return str(valor)


def _achatar(obj: Any, prefixo: str = "") -> list[tuple[str, str]]:
    """Achata dicts/listas aninhados em pares (chave, valor) textuais.

    Dicts viram ``pai.filho``; listas de dicts viram ``pai[0].filho``;
    listas de escalares viram um único valor separado por ``;``.
    """
    if isinstance(obj, dict):
        pares: list[tuple[str, str]] = []
        for chave, valor in obj.items():
            nova_chave = f"{prefixo}.{chave}" if prefixo else str(chave)
            pares.extend(_achatar(valor, nova_chave))
        return pares
    if isinstance(obj, (list, tuple)):
        if not obj:
            return [(prefixo, "")]
        if all(not isinstance(v, (dict, list, tuple)) for v in obj):
            return [(prefixo, _formatar_valor(list(obj)))]
        pares = []
        for indice, item in enumerate(obj):
            pares.extend(_achatar(item, f"{prefixo}[{indice}]"))
        return pares
    return [(prefixo, _formatar_valor(obj))]


def escrever_csv(relatorio: dict, caminho: str | Path) -> Path:
    """Escreve o relatório em CSV com colunas ``secao,chave,valor``.

    O formato "longo" (uma linha por campo) acomoda seções com estruturas
    diferentes (sistema, rede, disco, portas, processos) sem perder dados
    e abre bem em planilhas para conferência rápida.
    """
    destino = Path(caminho)

    def _escrever(arquivo) -> None:
        escritor = csv.writer(arquivo)
        escritor.writerow(["secao", "chave", "valor"])
        for secao, conteudo in relatorio.items():
            if isinstance(conteudo, (dict, list)):
                for chave, valor in _achatar(conteudo):
                    escritor.writerow([secao, chave, _escapar_formula_csv(valor)])
            else:
                escritor.writerow(
                    [secao, "", _escapar_formula_csv(_formatar_valor(conteudo))]
                )

    return _escrever_atomico(destino, _escrever)
