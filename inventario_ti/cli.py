"""Interface de linha de comando do inventário de TI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .coletores import montar_relatorio
from .relatorio import escrever_csv, escrever_json


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inventario-ti",
        description=(
            "Coleta informações do sistema (SO, CPU, memória, disco, rede, "
            "portas TCP em escuta e processos) e gera um relatório de "
            "inventário em JSON e/ou CSV."
        ),
    )
    parser.add_argument(
        "--formato",
        choices=["json", "csv", "ambos"],
        default="ambos",
        help="formato do relatório (padrão: ambos)",
    )
    parser.add_argument(
        "--saida",
        default="relatorio_inventario",
        help=(
            "caminho base de saída, sem extensão ou com .json/.csv; "
            "a extensão é ajustada conforme --formato "
            "(padrão: relatorio_inventario)"
        ),
    )
    parser.add_argument(
        "--resumo",
        action="store_true",
        help="imprime um resumo legível do inventário no terminal",
    )
    parser.add_argument(
        "--sem-processos",
        action="store_true",
        help="não coleta a lista de processos principais",
    )
    parser.add_argument(
        "--limite-processos",
        type=int,
        default=10,
        help="quantidade máxima de processos no relatório (padrão: 10)",
    )
    parser.add_argument("--versao", action="version", version=f"%(prog)s {__version__}")
    return parser


def _resolver_saidas(formato: str, saida: str) -> dict[str, Path]:
    """Resolve os caminhos finais a partir de --formato e --saida."""
    base = Path(saida)
    if saida.endswith(("/", "\\")) or base.is_dir():
        base = base / "relatorio_inventario"
    # remove extensão conhecida para poder gerar .json/.csv de forma limpa
    if base.suffix.lower() in {".json", ".csv"}:
        base = base.with_suffix("")
    saidas: dict[str, Path] = {}
    if formato in {"json", "ambos"}:
        saidas["json"] = base.with_suffix(".json")
    if formato in {"csv", "ambos"}:
        saidas["csv"] = base.with_suffix(".csv")
    return saidas


def _formatar_bytes(valor: int | float | None) -> str:
    if valor is None:
        return "desconhecido"
    tamanho = float(valor)
    for unidade in ("B", "KiB", "MiB", "GiB", "TiB"):
        if tamanho < 1024 or unidade == "TiB":
            return f"{tamanho:.1f} {unidade}" if unidade != "B" else f"{int(tamanho)} B"
        tamanho /= 1024
    return f"{tamanho:.1f} TiB"  # pragma: no cover


def _formatar_uptime(segundos: float | None) -> str:
    if segundos is None:
        return "desconhecido"
    total = int(segundos)
    dias, resto = divmod(total, 86400)
    horas, resto = divmod(resto, 3600)
    minutos = resto // 60
    partes = []
    if dias:
        partes.append(f"{dias}d")
    partes.append(f"{horas}h")
    partes.append(f"{minutos}min")
    return " ".join(partes)


def imprimir_resumo(relatorio: dict, arquivo=None) -> None:
    """Imprime um resumo legível do relatório."""
    saida = arquivo if arquivo is not None else sys.stdout
    sistema = relatorio.get("sistema", {})
    rede = relatorio.get("rede", {})
    disco = relatorio.get("disco", {})
    raiz = disco.get("raiz", {}) if isinstance(disco, dict) else {}
    portas = relatorio.get("portas", [])
    processos = relatorio.get("processos", [])

    def linha(rotulo: str, valor) -> None:
        print(f"  {rotulo:<22} {valor}", file=saida)

    print("Resumo do inventário", file=saida)
    print("-" * 60, file=saida)
    linha("Gerado em:", relatorio.get("gerado_em", ""))
    linha("Hostname:", sistema.get("hostname", ""))
    linha(
        "Sistema operacional:",
        f"{sistema.get('sistema_operacional', '')} {sistema.get('versao_so', '')}".strip(),
    )
    linha("Arquitetura:", sistema.get("arquitetura", ""))
    linha("CPU:", sistema.get("cpu_modelo") or sistema.get("processador") or "")
    linha(
        "Núcleos (lógicos/fís.):",
        f"{sistema.get('cpu_logicos')} / {sistema.get('cpu_fisicos')}",
    )
    linha("Memória total:", _formatar_bytes(sistema.get("memoria_total_bytes")))
    linha(
        "Memória disponível:",
        _formatar_bytes(sistema.get("memoria_disponivel_bytes")),
    )
    linha("Uptime:", _formatar_uptime(sistema.get("uptime_segundos")))
    linha("Usuário:", sistema.get("usuario") or "")
    linha("IPs:", ", ".join(rede.get("ips", [])))
    linha(
        "Interfaces:",
        ", ".join(i.get("nome", "") for i in rede.get("interfaces", [])),
    )
    linha(
        "Disco (/) livre/total:",
        f"{_formatar_bytes(raiz.get('livre_bytes'))} / "
        f"{_formatar_bytes(raiz.get('total_bytes'))} "
        f"({raiz.get('usado_percentual')}% usado)",
    )
    portas_txt = ", ".join(str(p.get("porta")) for p in portas[:15])
    if len(portas) > 15:
        portas_txt += f", ... (+{len(portas) - 15})"
    linha(f"Portas TCP em escuta ({len(portas)}):", portas_txt or "nenhuma detectada")
    if processos:
        top = processos[0]
        linha(
            "Processo topo (memória):",
            f"{top.get('nome')} (pid {top.get('pid')}, "
            f"{top.get('memoria_percentual')}% mem)",
        )


def main(argv: list[str] | None = None) -> int:
    parser = construir_parser()
    args = parser.parse_args(argv)

    relatorio = montar_relatorio(
        incluir_processos=not args.sem_processos,
        limite_processos=max(0, args.limite_processos),
    )

    saidas = _resolver_saidas(args.formato, args.saida)
    if "json" in saidas:
        caminho = escrever_json(relatorio, saidas["json"])
        print(f"Relatório JSON gerado: {caminho}")
    if "csv" in saidas:
        caminho = escrever_csv(relatorio, saidas["csv"])
        print(f"Relatório CSV gerado: {caminho}")

    if args.resumo:
        print()
        imprimir_resumo(relatorio)

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
